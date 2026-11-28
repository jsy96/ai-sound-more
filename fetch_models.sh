#!/usr/bin/env bash
# Pre-populate HF cache layout via the ai-mirror so huggingface_hub works
# with HF_HUB_OFFLINE=1 (live mirror lacks x-repo-commit header required by
# hub >=0.28; curl GET works fine).
# Usage: bash fetch_models.sh
set -e
MIRROR=https://dl.leige.online
HUB="$HOME/.cache/huggingface/hub"
CKPT="./checkpoints"   # seed-vc local cache_dir (run from seed-vc/)

fetch_repo() {  # fetch_repo <org/repo> <file> <dest_root>
  local repo="$1" file="$2" root="$3"
  local dir="$root/models--${repo//\//--}"
  local sha
  sha=$(curl -s --ssl-revoke-best-effort "$MIRROR/api/models/$repo" | \
        uv run --no-project python -c "import json,sys; print(json.load(sys.stdin)['sha'])")
  mkdir -p "$dir/snapshots/$sha" "$dir/refs"
  echo -n "$sha" > "$dir/refs/main"
  local dest="$dir/snapshots/$sha/$(basename "$file")"
  if [ ! -s "$dest" ]; then
    echo "fetch $repo/$file @ ${sha:0:8}"
    curl -fL --ssl-revoke-best-effort --retry 20 --retry-all-errors --retry-delay 3 \
      -C - --speed-limit 10240 --speed-time 30 --connect-timeout 20 \
      -o "$dest" "$MIRROR/$repo/resolve/main/$file"
  fi
  echo "$dest"
}

# seed-vc local checkpoints (cache_dir=./checkpoints inside seed-vc/)
mkdir -p "$CKPT"
fetch_repo lj1995/VoiceConversionWebUI rmvpe.pt "$CKPT"
fetch_repo funasr/campplus campplus_cn_common.bin "$CKPT"

# default hub cache: whisper-small + bigvgan
for f in config.json model.safetensors preprocessor_config.json \
         generation_config.json tokenizer_config.json vocab.json merges.txt; do
  fetch_repo openai/whisper-small "$f" "$HUB"
done
for f in config.json bigvgan_generator.pt; do
  fetch_repo nvidia/bigvgan_v2_44khz_128band_512x "$f" "$HUB"
done
echo "all model files cached."
