# E1.C1 runtime aislado: réplica del entorno de la tarea (ubuntu:24.04, WORKDIR /root) con los paquetes que
# instalaron los agentes, fijados en requirements.lock. La instalación ocurre aquí (una vez); las ejecuciones usan
# --network none, sistema de ficheros de solo lectura y solo /root (el directorio de trabajo) escribible.
# No contiene el oráculo, el verificador ni los casos reservados.
FROM ubuntu:24.04@sha256:168a88cc61bdd95c8f871e3903d4e0a525e340c2b28a70dadd6d1503ecc7c391
ENV DEBIAN_FRONTEND=noninteractive
RUN apt-get update && apt-get install -y python3 python3-pip python3-venv && rm -rf /var/lib/apt/lists/*
COPY requirements.lock /tmp/requirements.lock
RUN pip3 install --no-cache-dir --break-system-packages -r /tmp/requirements.lock && rm /tmp/requirements.lock
WORKDIR /root
