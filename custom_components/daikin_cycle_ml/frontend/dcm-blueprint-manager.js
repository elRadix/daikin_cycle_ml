/* #1006: shared read-only blueprint inventory and update review.
 * HA blueprint/list exposes metadata, not trusted file contents. Neither
 * a source URL nor a description version authorizes replacing local YAML.
 */
(() => {
  "use strict";

  const DOMAINS = ["automation", "script"];
  const CATALOG_ID = /^[a-z][a-z0-9_]*$/;
  const VERSION = /^\d{1,8}\.\d{1,8}\.\d{1,8}$/;
  const DESCR_VERSION = /\bVersion\s+(\d{1,8}\.\d{1,8}\.\d{1,8})(?![\w+-]|\.\d)/gi;
  const SOURCE = /^https:\/\/(?:raw\.githubusercontent\.com\/elRadix\/daikin_cycle_ml\/|github\.com\/elRadix\/daikin_cycle_ml\/(?:blob|raw)\/)(?:refs\/(?:heads|tags)\/)?[\w.-]+\/blueprints\/(automation|script)\/daikin_cycle_ml\/(\w+)\.yaml$/;
  const FILE = /^(?:elRadix|daikin_cycle_ml)\/([a-z][a-z0-9_]*)\.yaml$/;
  const isRecord = value => Boolean(value && typeof value === "object" && !Array.isArray(value));
  const entries = value => isRecord(value) ? Object.entries(value) : [];
  const official = (url, domain, id) => {
    const m = typeof url === "string" && SOURCE.exec(url);
    return Boolean(m && m[1] === domain && m[2] === id);
  };

  function descriptionVersion(description) {
    if (typeof description !== "string") return null;
    const versions = [...description.matchAll(DESCR_VERSION)];
    return versions.length === 1 ? versions[0][1] : null;
  }

  function compareVersions(a, b) {
    const first = a.split(".").map(Number), second = b.split(".").map(Number);
    const index = first.findIndex((part, i) => part !== second[i]);
    return index === -1 ? 0 : Math.sign(first[index] - second[index]);
  }

  async function load(hass, catalog, previous) {
    // All supported catalog domains have independent failure states.
    const domains = DOMAINS.filter(domain => entries(catalog).some(([, row]) => row && row.domain === domain));
    const admin = hass?.user?.is_admin === true;
    const result = await Promise.all(domains.map(async domain => {
      if (!admin) return [domain, { status: "admin_required", files: {} }];
      // Planner supplies the previous result only within the same entry, user and catalog.
      const cached = previous?.domains?.[domain];
      if (cached?.status === "ready") return [domain, cached];
      try {
        const files = await hass.callWS({ type: "blueprint/list", domain });
        if (isRecord(files)) return [domain, { status: "ready", files }];
      } catch {
        // An offline or forbidden domain is not evidence that the file is absent.
      }
      return [domain, { status: "unavailable", files: {} }];
    }));
    const count = result.filter(([, row]) => row.status === "ready").length;
    const status = !admin ? "admin_required" : !count ? "unavailable"
      : count === domains.length ? "ready" : "partial";
    return { status, domains: Object.fromEntries(result) };
  }

  function review(inventory, catalog, instances, options = {}) {
    const rows = entries(catalog).map(([id, value]) => {
      const info = isRecord(value) ? value : {}, domain = info.domain;
      const consumers = entries(instances)
        .filter(([entity, row]) => entity.startsWith(domain + ".") && row?.blueprint === id)
        .map(([entity, row]) => ({ id: entity, enabled: typeof row.enabled === "boolean" ? row.enabled : null }))
        .sort((a, b) => a.id.localeCompare(b.id));
      const availableVersion = typeof info.version === "string" && VERSION.test(info.version) ? info.version : null;
      const row = { id, domain, name: id, localVersion: null, availableVersion, path: null,
        status: "unverified", reason: "invalid_catalog", consumers, canUpdate: false };
      if (!DOMAINS.includes(domain) || !CATALOG_ID.test(id) || !availableVersion || !official(info.url, domain, id)) {
        return row;
      }

      const listed = inventory?.domains?.[domain];
      if (listed?.status !== "ready") {
        row.status = "unavailable";
        row.reason = inventory?.status === "admin_required" || listed?.status === "admin_required"
          ? "admin_required" : "inventory_unavailable";
        return row;
      }
      // A similarly named file in an unrecognized folder must not be called
      // missing: it could be the intentionally customized local installation.
      const matches = entries(listed.files).filter(([path]) => path.split("/").at(-1) === id + ".yaml");
      if (!matches.length) return { ...row, status: "missing", reason: "" };
      if (matches.length > 1) return { ...row, reason: "ambiguous_file" };
      const [[path, file]] = matches;
      const md = file?.metadata;
      row.path = path;
      if (!FILE.test(path) || file?.error || !official(md?.source_url, domain, id)
        || (md?.domain !== undefined && md.domain !== domain)) return { ...row, reason: "unverified_source" };
      if (typeof md.name === "string" && md.name.trim()) row.name = md.name;
      row.localVersion = descriptionVersion(md.description);
      if (!row.localVersion) return { ...row, reason: "unknown_version" };

      const cmp = compareVersions(row.localVersion, availableVersion);
      row.status = cmp < 0 ? "update_available" : cmp > 0 ? "newer" : "current";
      row.reason = "";
      if (cmp < 0) {
        const relevantHold = Array.isArray(options.held) && options.held.some(hold =>
          hold?.blueprint === id || (typeof hold?.automation === "string" && consumers.some(c => c.id === hold.automation)));
        row.reason = relevantHold ? "active_hold" : consumers.some(c => c.enabled === true) ? "active_consumer"
          : !isRecord(instances) || consumers.some(c => c.enabled === null) ? "consumer_binding_unknown" : "unverified_content";
      }
      return row;
    });
    return { rows, updates: rows.filter(row => row.status === "update_available").length,
      canUpdate: false, reason: "review_only" };
  }

  globalThis.DCMBlueprintManager = Object.freeze({ load, review });
})();
