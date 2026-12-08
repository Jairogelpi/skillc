# E1.C1.05 — imagen del compilador: el binario `skillc-compile` (Linux) sobre el runtime de la tarea, que aporta el
# intérprete de Python del frontend (`pyfacts.py`, solo biblioteca estándar).
#
# Contexto de construcción: un directorio preparado por compile.py con SOLO Cargo.toml, Cargo.lock, src/ y
# frontend/ (nunca data/, oracle/ ni verifier/).
FROM rust:1 AS build
WORKDIR /src
COPY Cargo.toml Cargo.lock ./
COPY src ./src
RUN cargo build --release --locked --bin skillc-compile

FROM skillc-e1c1-runtime:1
COPY --from=build /src/target/release/skillc-compile /usr/local/bin/skillc-compile
COPY frontend/pyfacts.py /opt/skillc/pyfacts.py
ENV SKILLC_PYFACTS=/opt/skillc/pyfacts.py
