# syntax=docker/dockerfile:1
ARG PYTHON_BASE
FROM ${PYTHON_BASE}
LABEL org.opencontainers.image.title="DCM isolated genuine EMHASS solver" org.elradix.dcm.lab.role="solver"
ENV PATH="/opt/dcm-solver/bin:${PATH}" PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 HOME=/tmp TZ=UTC PIP_DISABLE_PIP_VERSION_CHECK=1 OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1
# Same native dependency as repository EMHASS CI. Package inventory captured.
RUN apt-get update && apt-get install -y --no-install-recommends libgomp1 && rm -rf /var/lib/apt/lists/*
COPY requirements.lock /opt/dcm-provenance/requirements.lock
RUN --mount=type=bind,source=wheelhouse,target=/opt/dcm-wheelhouse,ro python -m venv /opt/dcm-solver && /opt/dcm-solver/bin/python -m pip install --no-index --find-links=/opt/dcm-wheelhouse --require-hashes --no-deps -r /opt/dcm-provenance/requirements.lock
COPY preflight.py /opt/dcm-provenance/preflight.py
COPY expected-role.json pip-check-allow.json /opt/dcm-provenance/
RUN /opt/dcm-solver/bin/python /opt/dcm-provenance/preflight.py build-inventory solver > /opt/dcm-provenance/inventory.json && chmod -R a+rX /opt/dcm-provenance /opt/dcm-solver
USER 65532:65532
WORKDIR /work
ENTRYPOINT ["/opt/dcm-solver/bin/python"]
