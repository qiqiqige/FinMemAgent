# Docker Desktop storage on E drive

This workstation uses Docker Desktop with the WSL2 backend. The Docker WSL data directory is physically stored on `E:\DockerDesktop\wsl`.

Docker Desktop still opens the compatibility path `%LOCALAPPDATA%\Docker\wsl`. That path is a Windows directory junction whose target is `E:\DockerDesktop\wsl`. This keeps Docker Desktop configuration compatible while moving the large `docker_data.vhdx` away from the system drive.

## Verify the location

```powershell
Get-Item "$env:LOCALAPPDATA\Docker\wsl" |
  Format-List FullName,Attributes,LinkType,Target

Get-Item "E:\DockerDesktop\wsl\disk\docker_data.vhdx" |
  Select-Object FullName,Length

docker system df
```

The physical VHDX should be under `E:\DockerDesktop\wsl\disk`. Do not move or delete it while Docker Desktop is running.

## Restart after a storage change

```powershell
docker compose down --remove-orphans
docker desktop stop
wsl --shutdown
docker desktop start
docker compose up -d
powershell -NoProfile -ExecutionPolicy Bypass -File scripts/windows/health_stack.ps1
```

## Space notes

The vLLM image is large. Check E drive free space before starting the vLLM container. Build cache can be removed safely with `docker builder prune -af`. Compacting the VHDX requires an elevated administrator shell and Docker Desktop must be stopped first.
