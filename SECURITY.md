# Security policy

Lazarus runs code that a language model wrote. Keeping that code inside its
sandbox is the most important security property of the project, so reports
are very welcome.

## Supported versions

Only the newest release and the `main` branch get security fixes.

## Reporting a vulnerability

Please **do not open a public issue**. Report it privately through GitHub:
on the repository's **Security** tab, choose **Report a vulnerability**. Include
what you found, how to reproduce it, and what an attacker could do with it.

You will get an answer within a week. Once a fix is out, the advisory is
published, with credit to you if you want it.

## In scope

- Generated or uploaded code that escapes its sandbox container (network
  access, writes outside its work folder, access to the host or the Docker
  socket)
- Generated code that runs anywhere other than a sandbox container
- Injection through uploaded COBOL, copybooks or test inputs (into shell
  commands, SQL, file paths or HTML)
- CSRF or other ways for a web page to drive the app

## Not in scope

The app has no login. It is built to run on one machine and publishes every
port on `127.0.0.1` only (see [docs/architecture.md](docs/architecture.md)).
Problems that only exist when you expose it to a network yourself are not
vulnerabilities, but tell us if the documentation could warn more clearly.
