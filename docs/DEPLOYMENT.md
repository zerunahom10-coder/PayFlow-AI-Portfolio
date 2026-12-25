# Deployment checklist

## 1. Publish the source on GitHub
Create a new repository (start private if you prefer). From the extracted project folder:
```powershell
git init
git add .
git commit -m "PayFlow AI Pro secure workspace and review workflow"
git branch -M main
git remote add origin YOUR_GITHUB_REPOSITORY_URL
git push -u origin main
```
Replace the placeholder with your own repository URL. Do not commit `.env`, `data/`, credentials, tokens or local DBs. The CI workflow runs tests, JS syntax, public Compose config validation and a containerized HTTP smoke test. Check the Actions tab for the actual result before claiming CI success.

## 2. Preview publicly on a small Linux host (optional)
This is a candidate configuration for a fictional public demo. An AWS VM (EC2/Lightsail) or equivalent Docker-capable Linux host, account, DNS domain and budget are required. Hosting/registration may incur charges; review actual charges and choose a budget before creating infrastructure. No account or resources were created for you.

- Provision a supported Linux server and install a current Docker Engine + Compose plugin using the provider's official installation instructions.
- Use SSH key authentication. Restrict inbound SSH to your own IP; allow HTTP/HTTPS for the demo. Do not expose ports 8000, 8001 or 8002 externally.
- Point a domain or subdomain you control at the server IP. Use no bank branding or bank domain.
- Transfer your repository source to the server. Create `.env` using `.env.example` and set PAYFLOW_DOMAIN to your actual DNS name. Never commit it. Public mode enforces HTTPS and Secure cookies, and local fault-injection actions are disabled.
- Check that subnet 172.29.42.0/24 is free on the Docker host; if it overlaps, edit the static proxy IP and Uvicorn trusted-proxy address together. The proxy is the only trusted forwarding IP.
- Start the public stack from the project directory:

```bash
docker compose -f compose.public.yaml config --quiet
docker compose -f compose.public.yaml up --build -d --wait
docker compose -f compose.public.yaml ps
```

Caddy attempts certificate issuance for your domain; correct DNS, reachable ports and a supported certificate issuer are necessary. Open the HTTPS URL only when TLS is valid. Check owner registration, logout, a separate workspace and reviewer flow; use fictional data only. Check application logs and the worker. Do not show a public demo as production banking software. Keep the local source and data backed up; stop services and take a consistent volume backup before risky updates. Avoid `down -v` (destroys the project's volume).

## 3. Optional manually triggered deployment
The included `.github/workflows/deploy.yml` runs tests/build before releasing a selected main revision, via SSH, to a host you control. It is not configured or exercised. Set the GitHub production environment to require your approval if supported. Configure secrets `DEPLOY_HOST`, `DEPLOY_USER`, `DEPLOY_SSH_KEY`, `DEPLOY_KNOWN_HOSTS` (verified host public key, not blind acceptance). Use a dedicated restricted host user that can manage the demo Docker project; Docker access is privileged. Store the domain configuration remotely at `$HOME/payflow-config/.env` with restrictive permissions. Install Docker/Compose first and ensure the volume is backed up. The workflow archives only tracked files, creates a revision release folder and runs Compose with the domain config. No automatic rollback is implemented. On failure inspect logs; previously extracted release directories can be redeployed manually with the same Compose project name. Never put SSH keys in the repository.

## What is still unverified
Live Docker build, certificate issuance, DNS, cloud service access, GitHub Actions and browser interactions in the upgraded version. No hosting was purchased or configured. Check the items above with an owner-controlled account before publicly using the project. It is not appropriate for real financial decisions.
