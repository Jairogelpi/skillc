# E1.C1.08: imagen de las líneas base con agente (B0, B1, B2).
# Es la imagen del runtime (ubuntu:24.04, python3 y los 17 paquetes fijados de las trazas, preinstalados) más
# Node 22 y Claude Code fijado. Los agentes compiten así con las mismas dependencias que el programa compilado y
# no pagan su instalación en cada ejecución. No contiene el oráculo, los verificadores, los casos ni ninguna clave:
# la clave de la API entra solo como variable de entorno al lanzar el contenedor.
FROM node:22-bookworm-slim@sha256:be979e5523c76fa4d5ca4ebd3099078f220aa47ec39c48ad5b5df9314debd6eb AS node

FROM skillc-e1c1-runtime:1
COPY --from=node /usr/local/bin/node /usr/local/bin/node
COPY --from=node /usr/local/lib/node_modules /usr/local/lib/node_modules
RUN ln -s ../lib/node_modules/npm/bin/npm-cli.js /usr/local/bin/npm \
    && npm install -g --no-fund --no-audit @anthropic-ai/claude-code@2.1.339 \
    && npm cache clean --force \
    && claude --version
ENV DISABLE_AUTOUPDATER=1 \
    CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC=1 \
    DISABLE_TELEMETRY=1 \
    DISABLE_ERROR_REPORTING=1 \
    IS_SANDBOX=1
# HOME del agente separado de /root (su directorio de trabajo), para que la configuración de Claude Code no
# aparezca como efecto. Las habilidades de B1/B2 se montan en /agent-home/.claude/skills.
RUN mkdir -p /agent-home/.claude
WORKDIR /root
