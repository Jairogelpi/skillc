# Entorno de EVALUACIÓN de E1.C1 (verificador ampliado y verificador original).
# Réplica del entorno real del verificador: la imagen de la tarea (environment/Dockerfile: ubuntu:24.04 + python3)
# más las dependencias que instala verifier/test.sh. El compilador y los programas evaluados nunca se ejecutan en
# esta imagen ni ven sus ficheros.
FROM ubuntu:24.04
ENV DEBIAN_FRONTEND=noninteractive
RUN apt-get update && apt-get install -y python3 python3-pip python3-venv && rm -rf /var/lib/apt/lists/*
RUN pip3 install --no-cache-dir --break-system-packages pytest==8.3.3 numpy==1.26.4 scipy==1.11.4 cvxpy==1.4.2
WORKDIR /eval
