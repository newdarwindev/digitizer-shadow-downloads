"""Publish an already signed Android binary. Generate the site from release bodies."""
from hashlib import sha256
from html import escape
from pathlib import Path
import json
import os
import re
import shutil
import ssl
import subprocess
import sys
from string import Template

SIGNER="a006eb4e3182e6f35e2c81bc835713e34623284a205f98474f4c850fd73fb319"
REPO="newdarwindev/digitizer-shadow-downloads"
TAG=r"v[0-9]+\.[0-9]+\.[0-9]+"

def check(value,message):
    if not value:raise RuntimeError(message)

def render(history,digest,size):
    items=[]
    for release in history:
        tag=release["tag_name"]
        check(re.fullmatch(TAG,tag),"Invalid tag")
        url=f"https://github.com/{REPO}/releases/tag/{tag}"
        date=release["published_at"][:10]
        body=[]
        for line in release["body"].splitlines():
            if line.startswith("- "):body.append("<li>"+escape(line[2:])+"</li>")
        check(body,"Expected release bullets")
        items.append(f'<article><div><a href="{url}">{tag}</a><time>{escape(date)}</time></div><ul>{"".join(body)}</ul></article>')
    arrows=tuple(map(int,history[0]["tag_name"][1:].split(".")))>=(3,2,0)
    return Template(Path("template.html").read_text()).substitute(
        style="arrows" if arrows else "numbers",instruction="tap the magenta arrow or its caption" if arrows else "try a numbered copy",
        tag=history[0]["tag_name"],size=f"{size/1024:.0f} KB",digest=digest,history="".join(items),signer=SIGNER)

def publish():
    root=Path("releases")
    current=max((p for p in root.glob("v*") if p.is_dir() and re.fullmatch(TAG,p.name)),
                key=lambda p:tuple(map(int,p.name[1:].split("."))),default=None)
    if not current:return False
    tag=current.name
    apk=current/f"DigitizerShadow-{tag}.apk"
    sums=current/"SHA256SUMS"
    notes=current/"notes.md"
    digest=sha256(apk.read_bytes()).hexdigest()
    check(sums.read_text().strip()==f"{digest}  {apk.name}","APK checksum mismatch")
    tools=Path(os.environ["ANDROID_HOME"])/"build-tools"
    signer=tools/"35.0.0"/"apksigner"
    if not signer.is_file():signer=sorted(tools.glob("*/apksigner"))[-1]
    report=subprocess.check_output([signer,"verify","--print-certs-pem",apk],text=True)
    certs=re.findall("-----BEGIN CERTIFICATE-----.*?-----END CERTIFICATE-----",report,re.S)
    digests=[sha256(ssl.PEM_cert_to_DER_cert(pem)).hexdigest() for pem in certs]
    print("Verified certificate digests",digests)
    check(digests==[SIGNER],"Signer mismatch")
    def releases():
        entries=json.loads(subprocess.check_output(["gh","api","repos/"+REPO+"/releases?per_page=100"]))
        return [x for x in entries if not x["draft"] and not x["prerelease"]]
    existing=next((r for r in releases() if r["tag_name"]==tag),None)
    if not existing:
        subprocess.run(["gh","release","create",tag,"--verify-tag","--title","Digitizer Shadow "+tag,
                        "--notes-file",notes,apk,sums],check=True)
    history=releases()
    check(history and history[0]["tag_name"]==tag,"Refusing to replace a newer release")
    assets={a["name"]:a for a in history[0]["assets"]}
    for asset in [apk,sums]:
        meta=assets[asset.name]
        check(meta["state"]=="uploaded" and meta["size"]==asset.stat().st_size,"Upload incomplete")
        if meta.get("digest"):check(meta["digest"]=="sha256:"+sha256(asset.read_bytes()).hexdigest(),"Asset digest differs")
    out=Path("_site")
    out.mkdir(exist_ok=True)
    (out/"index.html").write_text(render(history,digest,apk.stat().st_size))
    for path in [apk,sums]:shutil.copyfile(path,out/path.name)
    return True

if __name__=="__main__":
    if sys.argv[1:]==["--test"]:
        sample=render([{"tag_name":"v1.2.3","body":"- First\n- Test <script>","published_at":"2026-01-01"}],"4"*64,81920)
        check('href="DigitizerShadow-v1.2.3.apk"' in sample and "&lt;script&gt;" in sample and "<script>" not in sample,"Template test failed")
        print("APK link and changelog rendering passed")
    elif sys.argv[1:]==["--publish"]:
        check(os.environ.get("GITHUB_REPOSITORY")==REPO and os.environ.get("GITHUB_REF")=="refs/heads/main","Run on main")
        with open(os.environ["GITHUB_OUTPUT"],"a") as f:print("ready="+str(publish()).lower(),file=f)
    else:raise SystemExit("Use --test or --publish")
