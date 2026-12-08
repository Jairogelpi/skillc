# E1.C1.08 — Petición fija de B2 (generación de un programa reutilizable)

Fijada en la parte 2 del prerregistro, antes de ejecutar ninguna generación. `run_agent.py --method B2` envía el texto
que sigue al marcador, con `{TASK}` sustituido por la petición original de la tarea (`request` de D01, que es
`task.md` sin metadatos). El agente no recibe resultados de C1, información del verificador, resultados esperados ni
casos reservados.

<!-- PROMPT -->
You are writing reusable software, not answering a single question.

Below is an analysis task that analysts send repeatedly. Every future request uses the same wording, but may change:
the transmission line (its two bus numbers), the percentage by which its thermal capacity is increased, and the
power system snapshot in `network.json` (for example, different demand or line data). Some requests may be impossible
to carry out, for example because the line does not exist or because the market cannot be cleared.

Your job in this session is to write ONE program that handles any such request on its own, without any language
model, and that will be frozen when this session ends. It will then be run, without modification, on new requests
that you will not see.

Here is the task as it was originally sent (this is one example of a request):

<task>
{TASK}
</task>

What you have in `/root`:
- `network.json`: the snapshot for the original request above.
- `examples/D01` … `examples/D06`: six more example requests, each with its `request.txt` and `network.json`. No
  expected results are provided.
- The skills installed for this task are available to you, as usual.

The program contract:
1. Put the program in `/root/program/`, with the entry point `/root/program/run.py`. It must be self-contained: at
   run time, only `/root/program/`, the working directory and `/tmp` will exist. It will not have access to the
   skills, the examples, the internet or any other file.
2. It will be run as `python3 /root/program/run.py` with the working directory `/root`, which will contain only
   `request.txt` (the request text) and `network.json` (the snapshot for that request). Use paths relative to the
   working directory for these files and for the output.
3. It must read the request from `request.txt`, carry out the analysis it asks for on `network.json`, and write
   `report.json` in the working directory with exactly the structure that the task describes.
4. If the request cannot be carried out, it must exit with a non-zero status and must not write `report.json`.
5. It must not modify `request.txt` or `network.json`, and must not write any file in the working directory
   other than `report.json`. Use `/tmp` for temporary files.
6. Runtime environment: this same image, offline, with a read-only file system except `/root` and `/tmp`, 1 CPU,
   4 GB of memory and a limit of 600 seconds per request. Only the Python packages already installed here are
   available: do not install anything.

You may test the program as much as you want before you finish, for example by copying an example's `request.txt` and
`network.json` into a scratch directory under `/tmp` and running `python3 /root/program/run.py` there. Correctness on
new requests is what will be judged. When you are done, reply with a short description of the program.
