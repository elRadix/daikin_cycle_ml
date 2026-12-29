# syntax=docker/dockerfile:1
ARG PYTHON_BASE
FROM ${PYTHON_BASE}
LABEL org.opencontainers.image.title="DCM isolated static and mutation tools" org.elradix.dcm.lab.role="tools"
ENV PATH="/opt/dcm-tools/bin:${PATH}" PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 HOME=/tmp TZ=UTC PIP_DISABLE_PIP_VERSION_CHECK=1
RUN apt-get update && apt-get install -y --no-install-recommends git ca-certificates && rm -rf /var/lib/apt/lists/*
COPY requirements.lock /opt/dcm-provenance/requirements.lock
RUN --mount=type=bind,source=wheelhouse,target=/opt/dcm-wheelhouse,ro python -m venv /opt/dcm-tools && /opt/dcm-tools/bin/python -m pip install --no-index --find-links=/opt/dcm-wheelhouse --require-hashes --no-deps -r /opt/dcm-provenance/requirements.lock
COPY preflight.py /opt/dcm-provenance/preflight.py
COPY expected-role.json pip-check-allow.json /opt/dcm-provenance/
RUN /opt/dcm-tools/bin/python /opt/dcm-provenance/preflight.py build-inventory tools > /opt/dcm-provenance/inventory.json && chmod -R a+rX /opt/dcm-provenance /opt/dcm-tools
USER 65532:65532
WORKDIR /work
ENTRYPOINT ["/opt/dcm-tools/bin/python"]
