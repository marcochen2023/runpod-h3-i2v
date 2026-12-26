# MiniMax H3 首尾幀(圖生影)環境。模型不放進映像檔:授權限制,而且 45 GB 的映像檔拉取比直接下載慢。
FROM python:3.12-slim-bookworm
RUN apt-get update && apt-get install -y --no-install-recommends git curl aria2 ffmpeg openssh-server ca-certificates procps libgl1 libegl1 libglib2.0-0 && rm -rf /var/lib/apt/lists/* /etc/ssh/ssh_host_*
COPY pod/versions.env pod/install.sh /opt/h3/pod/
RUN bash /opt/h3/pod/install.sh torch
RUN bash /opt/h3/pod/install.sh comfy
COPY pod /opt/h3/pod
COPY workflows /opt/h3/workflows
COPY examples /opt/h3/examples
EXPOSE 8188
CMD ["bash", "/opt/h3/pod/start.sh"]
