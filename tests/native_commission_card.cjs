// Run with Node and Playwright's Chromium. No Home Assistant endpoint is contacted.
const {chromium} = require("playwright");
const assert = require("node:assert/strict");
const path = require("node:path");

(async () => {
  const browser = await chromium.launch({args: ["--no-sandbox"]});
  try {
    const fixture = require("./fixtures/card_states_427.json");
    const entity = "sensor.daikin_cycle_ml_cycle_state";
    const entry = fixture.states[entity].attributes.configured_entry_id;
    assert(entry);
    for (const language of ["en", "nl", "fr"]) {
      const page = await browser.newPage({viewport: {width: 350, height: 760}});
      const errors = [];
      page.on("pageerror", e => errors.push(e.message));
      await page.addScriptTag({path: path.join(__dirname,
        "../custom_components/daikin_cycle_ml/frontend/dcm-native-commission.js")});
      await page.evaluate(({fixture, entity, language}) => {
        const card = document.body.appendChild(document.createElement("dcm-native-commission"));
        card.setConfig({entity, feedback: "sensor.feedback"});
        const review = {ticket: "ticket", mode: "ask", backend: "p1p2",
          original: -1, requested: 0, target: "climate.offset", feedback: "sensor.feedback",
          unit: "kelvin_delta"};
        window.calls = [];
        let phase = "shadow";
        let autonomous = "off";
        window.qualify = () => { review.can_enable = true; review.mode = "act"; };
        const ha = {
          user: {is_admin: false, id: "guest"},
          ...fixture, language,
          async callWS(payload) {
            window.calls.push(payload);
            if (payload.action === "review") return {...review, phase: "review"};
            if (payload.action === "status") return {...review, phase, autonomous};
            if (payload.action === "enable_unattended" || payload.action === "stop_unattended") {
              autonomous = payload.action === "enable_unattended" ? "idle" : "off";
              review.can_enable = false;
              return {phase: "queued"};
            }
            if (payload.action === "approve_ask" && payload.measured !== -1)
              throw new Error("approval_mismatch");
            phase = {approve_ask: "sending", confirm_adjustment: "held",
              restore: "returning", confirm_return: "restored"}[payload.action];
            return {phase: "queued"};
          }
        };
        card.hass = ha;
        window.signIn = () => { card.hass = {...ha, user: {is_admin: true, id: "owner"}}; };
      }, {fixture, entity, language});
      assert.equal(await page.locator("button").count(), 0);
      await page.evaluate(() => window.signIn());
      const click = label => page.getByRole("button", {name: label}).click({timeout: 5000});
      await click("Review without writing");
      const step = async (label, amount) => {
        await page.getByRole("button", {name: label}).waitFor({timeout: 5000});
        await page.locator("input").fill(String(amount));
        await click(label);
      };
      page.on("dialog", dialog => dialog.accept());
      await step("Approve one ask", 2);
      await page.getByText("approval mismatch").waitFor({timeout: 3000});
      await step("Approve one ask", -1);
      await step("Confirm the adjusted", 0);
      await step("Return to the original", 0);
      await step("Confirm return", -1);
      await page.getByText(/Original automation restored/).waitFor({timeout: 5000});
      const calls = await page.evaluate(() => window.calls);
      assert.deepEqual(calls.filter(c => !["review", "status"].includes(c.action)).map(c => [c.action, c.measured]),
        [["approve_ask", 2], ["approve_ask", -1], ["confirm_adjustment", 0], ["restore", 0], ["confirm_return", -1]]);
      assert(calls.every(c => c.type === "daikin_cycle_ml/native_commission" && c.entry_id === entry));
      assert(calls.filter(c => c.action === "approve_ask").every(c => c.verified_pairing_and_limits === true));
      assert.equal(await page.getByText("Enable unattended Act").count(), 0);
      await page.evaluate(() => window.qualify());
      await click("Refresh or resume");
      const enable = page.getByRole("button", {name: "Enable unattended Act"});
      await enable.waitFor({timeout: 3000});
      assert(await enable.isDisabled());
      if (process.env.COMMISSION_SCREENSHOT && language === "en")
        await page.screenshot({path: process.env.COMMISSION_SCREENSHOT, fullPage: true});
      await page.getByRole("checkbox").check();
      await enable.click();
      await page.getByText("Unattended · idle").waitFor({timeout: 5000});
      await click("Stop unattended control");
      await page.getByText(/Original automation restored/).waitFor({timeout: 5000});
      const actions = await page.evaluate(() => window.calls.filter(c => c.action.endsWith("_unattended")));
      assert.deepEqual(actions.map(c => c.action), ["enable_unattended", "stop_unattended"]);
      assert(actions[0].authorize_unattended && actions[0].verified_independent_reports);
      assert.deepEqual(errors, []);
      await page.close();
      console.log(language, "Commissioning consent, stop and restoration passed.");
    }
  } finally {
    await browser.close();
  }
})().catch(err => { console.error(err); process.exitCode = 1; });
