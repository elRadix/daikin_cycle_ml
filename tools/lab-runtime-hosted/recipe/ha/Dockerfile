# syntax=docker/dockerfile:1
# BASE references MUST be official Debian Bookworm, platform-matched and digest-pinned.
ARG NODE_BASE
ARG PYTHON_BASE
FROM ${NODE_BASE} AS node
FROM ${PYTHON_BASE}
LABEL org.opencontainers.image.title="DCM isolated HA test lab" org.elradix.dcm.lab.role="ha"
ENV PATH="/opt/dcm-lab/bin:${PATH}" NODE_PATH=/opt/dcm-browser/node_modules PLAYWRIGHT_BROWSERS_PATH=/opt/dcm-browser/browsers PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 HOME=/tmp TZ=UTC PIP_DISABLE_PIP_VERSION_CHECK=1
COPY --from=node /usr/local/bin/node /usr/local/bin/node
COPY --from=node /usr/local/lib/node_modules/npm /usr/local/lib/node_modules/npm
RUN ln -s /usr/local/lib/node_modules/npm/bin/npm-cli.js /usr/local/bin/npm && ln -s /usr/local/lib/node_modules/npm/bin/npx-cli.js /usr/local/bin/npx
# Wheelhouse + fully resolved hashed lock generated for this exact platform/Python.
COPY requirements.lock /opt/dcm-provenance/requirements.lock
COPY overrides.txt /opt/dcm-provenance/overrides.txt
RUN --mount=type=bind,source=wheelhouse,target=/opt/dcm-wheelhouse,ro python -m venv /opt/dcm-lab && /opt/dcm-lab/bin/python -m pip install --no-index --find-links=/opt/dcm-wheelhouse --require-hashes --no-deps -r /opt/dcm-provenance/requirements.lock
COPY package.json package-lock.json /opt/dcm-browser/
RUN apt-get update && apt-get install -y --no-install-recommends git ca-certificates && rm -rf /var/lib/apt/lists/*
# The only online steps are staged image build, not runtime. npm integrity from
# lock; Playwright exact browser install tied to package version. OS/browser
# inventory and hashes are captured before approval; deploy by final image digest/ID.
RUN cd /opt/dcm-browser && npm ci --ignore-scripts --omit=dev && ./node_modules/.bin/playwright install --with-deps --only-shell chromium && rm -rf /var/lib/apt/lists/* /root/.npm
COPY preflight.py /opt/dcm-provenance/preflight.py
COPY expected-role.json pip-check-allow.json /opt/dcm-provenance/
RUN /opt/dcm-lab/bin/python /opt/dcm-provenance/preflight.py build-inventory ha > /opt/dcm-provenance/inventory.json && chmod -R a+rX /opt/dcm-provenance /opt/dcm-browser /opt/dcm-lab
USER 65532:65532
WORKDIR /work
ENTRYPOINT ["/opt/dcm-lab/bin/python"]
