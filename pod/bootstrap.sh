#!/usr/bin/env bash
# 不用自製映像檔時的一行安裝:在 Runpod 官方 PyTorch 映像檔上執行
#   bash -c "curl -fsSL https://raw.githubusercontent.com/marcochen2023/runpod-h3-i2v/main/pod/bootstrap.sh | bash"
set -e
REF=${H3_REF:-main}; DIR=/opt/h3
mkdir -p $DIR && curl -fsSL --retry 5 "https://codeload.github.com/marcochen2023/runpod-h3-i2v/tar.gz/$REF" | tar xz -C $DIR --strip-components=1
exec bash $DIR/pod/start.sh
