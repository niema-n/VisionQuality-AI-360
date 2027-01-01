# Local DVC tool for MS03

This Docker image isolates DVC and its uv lock from MS03. Each dataset registry in
`services/ms03-data-engineering/tracking/` uses the local remote named
`local`, mounted at `/remote`. Keep that directory outside the Git workspace. The
qualification remote was `VisionQuality-AI-DVC/l04-remote` alongside the repository.

Run the following from the repository root after setting `$remote` to the local
remote on your machine. The restore starts in a fresh directory and mounts only
the registry metadata and the remote. DVC uses copy mode for its work files.

```powershell
docker build -t vq360-ms03-dvc:l04 services/ms03-data-engineering/dvc-tool
$remote = (Resolve-Path ../VisionQuality-AI-DVC/l04-remote).Path
$dataset = 'mvtec_ad-metal_nut' # also mvtec_ad-screw or mvtec_ad-bottle
$registry = (Resolve-Path "services/ms03-data-engineering/tracking/$dataset").Path
$restore = New-Item -ItemType Directory ("evidence/ms03-dvc-restore-" + [guid]::NewGuid())
Copy-Item -LiteralPath "$registry/.dvc" -Destination $restore.FullName -Recurse
Copy-Item "$registry/*.dvc" -Destination $restore.FullName
Copy-Item -LiteralPath "$registry/release.json" -Destination $restore.FullName
$mounts = @('--mount', "type=bind,source=$remote,target=/remote,readonly")
$mounts += @('--mount', "type=bind,source=$($restore.FullName),target=/tracking")
docker run --rm --network none @mounts vq360-ms03-dvc:l04 pull --jobs 6 source.dvc bronze-silver.dvc gold.dvc
```

Verify restored source bytes against `bronze-silver/bronze/files.parquet` and the
restored manifest bytes against each publication's `checksums.json`. The pinned
versions and checksum file digests are in `release.json`. The qualification also
compares the entire restored source inventory to its audited SHA-256 values
and checks the archived publication against the version in `release.json`.

To register a new qualified release, use a fresh metadata workspace, initialize
it with `dvc init --no-scm`, set `cache.type copy`, disable analytics and add the
default remote `local /remote`. Mount each qualified input read-only in the tool
container. Use the same output names as the registry:

```shell
dvc add --to-remote --remote-jobs 6 -o source /inputs/source
dvc add --to-remote --remote-jobs 6 -o bronze-silver /inputs/bronze-silver
dvc add --to-remote --remote-jobs 6 -o gold /inputs/gold
```

This transfers objects directly into the local remote with no intermediate copy
of the source in the registry workspace. Copy only the pointers, non-sensitive
configuration and release record into the tracked registry after verifying a
fresh restore. Keep the raw snapshot, including its original license and README,
private to this local archive. The catalogue declares CC BY-NC-SA 4.0. Preserve
its attribution and terms and use the snapshot for the corresponding non-commercial
work. [MVTec AD dataset](https://www.mvtec.com/company/research/datasets/mvtec-ad)
