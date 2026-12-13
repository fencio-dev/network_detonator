# Security

## Reporting

Please report vulnerabilities privately through GitHub's "Report a
vulnerability" (private security advisory) on this repository, not in a
public issue.

## What the system assumes

- **The room runs untrusted commands.** It is a Docker container with no
  network, a memory, process and CPU limit, and only the few capabilities
  its recorder needs. It writes to a throwaway view of a *copy* of the
  project, never to your files. When your own user can use `sudo` without a
  password, the command runs as root inside the container. For stronger
  isolation than plain Docker, run the room under gVisor or Firecracker.
  Never mount the Docker socket or a real folder into it.
- **A helper container handles the copy.** It runs only the detonator's own
  scripts, with no network.
- **Secrets are recognised by file name.** `.env*` (except `.env.example`,
  `.sample` and `.template`), `id_rsa*`, `*.pem`, `*.key`, `credentials`
  and `.netrc` are never read; a decoy stands in. `.ssh` and `.aws` folders
  are left out. Environment variables get canary values. **A secret kept in
  any other file is copied into the Docker volume** like the rest of your
  source.
- **The copy is in Docker.** Anyone who can use Docker on the machine can
  read it. `make clean-cache` deletes it.
- **Traces are sensitive.** They hold commands, file paths, and what was
  written to files. The contents of secret files are left out and the
  records are readable only by their owner, but a secret typed into a
  command is stored. While the server is down, calls are kept in full,
  including file contents, in `~/.detonator/spool.jsonl` until uploaded.
- **What leaves your machine.** Evidence about calls, including web results,
  goes to the decision services you connect. With `WEB_RAW_CHECK` on, the
  server also requests each fetched page a second time.
- **A flagged web result still reaches the model.** The check warns; it does
  not remove anything.
- **The API has no authentication by default.** It listens on 127.0.0.1
  only. Any local process can call it, including to have a folder copied and
  a command rehearsed. On a shared machine, use `make setup TOKEN=...`.
- **The identity tag is hook-attested.** A held call is tagged as
  approved by the user when the agent reported a permission prompt and then
  the call running. An agent with shell access on the same machine could in
  principle post those reports itself, and a token does not stop an agent
  that can read your files. Treat the tag as evidence, not proof.
- **Failing open is deliberate.** If the server cannot be reached, calls go
  ahead and are recorded locally; anyone who can stop the server can let
  calls through unjudged. The record shows the gap.
