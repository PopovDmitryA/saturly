import pathlib,subprocess,json
root=pathlib.Path('/home/dmitry/saturly')
token=(root/'cloudflare-token').read_text().strip()
state=root/'state/sent.json'
prefix="""import os
from app.config import get_settings
s=get_settings()
os.environ.update(CLOUDFLARE_ACCOUNT_ID='04fb3d222df77b169238dcb42c94ef2d', SATURLY_D1_DATABASE_ID='f9f632e2-15a2-44fa-a293-655a028b651b', SATURLY_DIGEST_STATE='/tmp/saturly-digest-sent.json', TELEGRAM_PROXY_URL=s.telegram_proxy_url, TELEGRAM_BOT_TOKEN=s.telegram_bot_token, TELEGRAM_ADMIN_CHAT_ID=str(s.telegram_admin_chat_id))
"""
if state.exists():
 prefix+="from pathlib import Path\nPath('/tmp/saturly-digest-sent.json').write_text("+repr(state.read_text())+")\n"
prefix+='os.environ["CLOUDFLARE_API_TOKEN"]='+repr(token)+'\n'
code=prefix+(root/'scripts/subscribers_digest.py').read_text()
r=subprocess.run(['docker','exec','-i','-e','PYTHONPATH=/app','srs_home-api-1','python','-'],input=code,text=True,capture_output=True)
if r.returncode:
 print('Report failed (credentials withheld):',r.stderr.splitlines()[-1].split(':')[0] if r.stderr else 'unknown')
 raise SystemExit(1)
# docker cp из контейнера падает на read-only маунтах (app/.env) — читаем файл через cat.
# Новых подписчиков не было — дайджест не пишет файл, сохранять нечего.
out=subprocess.run(['docker','exec','srs_home-api-1','sh','-c','[ -f /tmp/saturly-digest-sent.json ] && cat /tmp/saturly-digest-sent.json'],text=True,capture_output=True)
if out.returncode==0 and out.stdout:
 state.write_text(out.stdout)
 state.chmod(0o600)
subprocess.run(['docker','exec','srs_home-api-1','rm','-f','/tmp/saturly-digest-sent.json'],check=True)
print('D1 read and VPN Telegram delivery succeeded; state saved')
