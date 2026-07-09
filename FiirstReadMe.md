python=3.10
apt install curl -y
pip install huggingface_hub
pip install torch==2.1.2 torchvision==0.16.2 torchaudio==2.1.2 --index-url https://download.pytorch.org/whl/cu118
apt install python3.10-dev
pip install fairseq==0.12.2
pip install -r requirements.txt

python tools/rvc_stream_server.py --host 0.0.0.0 --port 6051 --profile telegram
python tools/rvc_stream_client_gui.py
REM CLI: python tools/rvc_stream_client.py --host <PUBLIC_IP> --port 6051 --output "CABLE Input"