# Security policy

## Reporting a vulnerability

Please do not open a public issue for a security problem.

Report it through [private vulnerability reporting](https://github.com/PDFCog/agent-toolkit/security/advisories/new)
on GitHub, or by email to <contact@pdfcog.com> with "security" in the subject. This covers the code in this
repository and the hosted PDFCog API and MCP server.

Include what you found, how to reproduce it and the version you used. We aim to answer within three working
days.

## Using these tools safely

- **Keep keys out of files.** Use `pdfcog login`, the `PDFCOG_API_KEY` environment variable or your MCP
  client's sign-in. The examples and configurations here use placeholders only.
- **Local files are off by default** for the agent tools. `PDFCog(files_dir="./inbox")` lets an agent read
  files inside that one folder and nowhere else.
- **A PDF is untrusted input.** Text read from a document may contain instructions aimed at your agent.
  Treat what comes back as data, and have the agent ask before it changes anything outside PDFCog.
- **Results are temporary links.** A file result is a download link that works without a key for one hour
  by default. Share it only with people who should see the file.
