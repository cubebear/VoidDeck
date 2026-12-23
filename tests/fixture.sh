#!/bin/bash
# Shared disposable Docker project for maintenance and restore tests.
cd "$(dirname "$0")/.."
source_root=$PWD
tmp=$(mktemp -d "$PWD/.smoke.XXXXXXXX")
name="mt-$(basename "$tmp" | cut -d. -f3 | tr '[:upper:]' '[:lower:]')"
project=voiddeck-$name
img="$project:local"
export VOIDDECK_CONFIG_VOLUME=1 VOIDDECK_BACKUP_DIR="$tmp/Backup With Spaces"
unset DATA_DIR DATA_VOLUME SINGBOX_CONFIG DESKTOP_IMAGE DESKTOP_PORT CODE_DIR DOWNLOADS_DIR SKILLS_DIR DESKTOP_DIR BOX_HOSTNAME
mkdir "$tmp/Test Project"
while IFS= read -r file; do
  mkdir -p "$tmp/Test Project/$(dirname "$file")"
  cp "$file" "$tmp/Test Project/$file"
done < tools/release-files.txt
cd "$tmp/Test Project"
. mac/lib-instance.sh
dir="instances/$name"
mkdir -p "$dir"
cp .env.example "$dir/.env"
instance_use "$name"
set_env DESKTOP_IMAGE "$img"
set_env DATA_VOLUME "${project}_config"
set_env DESKTOP_PORT "${TEST_PORT:-13082}"
set_env BOX_HOSTNAME test-maintenance
set_env SINGBOX_CONFIG "./$dir/sing-box.json"
set_env PROXY_URL ""
sed 's/"server": "host.docker.internal"/"server": "127.0.0.1"/;s/"server_port": 7890/"server_port": 1/' proxy/sing-box.json.example > "$dir/sing-box.json"
base_image="${TEST_IMAGE:-voiddeck-desktop:latest}"
docker image inspect "$base_image" >/dev/null
if docker volume inspect "${project}_config" >/dev/null 2>&1; then exit 1; fi
cleanup() {
  set +e
  dc down -v --timeout 4
  docker volume ls --format '{{.Name}}' | grep -E "^${project}_(restore-|scratch-)" | while read -r vol; do
    docker volume rm "$vol" >/dev/null
  done
  docker volume rm "${project}_config" "${project}_gateway"
  docker image rm "$img" >/dev/null
  docker image ls --format '{{.Repository}}:{{.Tag}}' | grep "^voiddeck-history:$project-" | while read -r history; do
    docker image rm "$history" >/dev/null
  done
  cd "$source_root"
  if [[ "$tmp" == "$source_root"/.smoke.???????? ]]; then rm -rf "$tmp"; fi
}
trap cleanup EXIT
if [ "${isolated_image:-0}" = 1 ]; then
  printf 'FROM %s\nLABEL voiddeck_fixture=%s\n' "$base_image" "$name" | docker build --network none -q -t "$img" -
else
  docker tag "$base_image" "$img"
fi
docker volume create "${project}_config" >/dev/null
docker run --rm --network none --entrypoint bash -v "${project}_config:/config" "$img" -ec '
  mkdir -p /config/.local/{bin,share/claude/versions}
  cp /bin/true /config/.local/share/claude/versions/test
  ln -s /config/.local/share/claude/versions/test /config/.local/bin/claude
  ln -s /config/no-such-target /config/dangling
  echo keep > /config/marker
'
apply_dmi_override
prepare_gateway
dc up -d --no-build
for i in $(seq 1 60); do
  if dc exec -T desktop pgrep -x xfce4-session >/dev/null 2>&1; then break; fi
  sleep 2
done
