"""Assemble the frozen VEKTALE I public-preview artifacts, without network access."""
import subprocess
from pathlib import Path
import shutil
import json
import hashlib
from markdown_it import MarkdownIt

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'release/VEKTALE-I-PUBLIC-PREVIEW'
(OUT/'brain/cli-failure.log').unlink(missing_ok=True)

def copy(source, target):
    src, dst = ROOT / source, OUT / target
    if src.resolve() == dst.resolve():
        return
    if not src.exists():
        raise FileNotFoundError(src)
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, dst)

EVIDENCE = {
    'outputs/generations/takeover-volcano-mira-3/final.mp4': 'examples/windows-volcano-mira.mp4',
    'outputs/acceptance/installed-brain-rainbow-nova.mp4': 'examples/installed-brain-rainbow-nova.mp4',
    'outputs/acceptance/android/feather-ondevice.mp4': 'examples/android-emulator-tree-shadow.mp4',
    'outputs/acceptance/web/web-export.webm': 'examples/chromium-local-rainbow.webm',
    'outputs/acceptance/android/app-screenshot.png': 'screenshots/android-emulator-app.png',
    'outputs/acceptance/android/frame-6s.png': 'screenshots/android-generated-frame.png',
    'outputs/acceptance/web/web-export.png': 'screenshots/chromium-export.png',
    'outputs/acceptance/web/web-plan.png': 'screenshots/chromium-plan.png',
}
for src, dst in EVIDENCE.items():
    copy(src, dst)
for src, dst in {
    'INKSCRIPT_SPEC.md':'docs/INKSCRIPT_SPEC.md',
    'SCENE_IR_SPEC.md':'docs/SCENE_IR_SPEC.md',
    'release/TAKEOVER_FINAL_REPORT.md':'evidence/TAKEOVER_FINAL_REPORT.md',
    'release/ACCEPTANCE_LEDGER.md':'evidence/ACCEPTANCE_LEDGER.md',
    'release/MODEL_AND_SYSTEM_CARD.md':'docs/MODEL_AND_SYSTEM_CARD.md',
    'release/MODEL_AND_SYSTEM_CARD.md':'docs/BASELINE_MODEL_AND_SYSTEM_CARD.md',
    'release/INSTALLATION_AND_PRIVACY.md':'docs/INSTALLATION_AND_PRIVACY.md',
    'release/INSTALLATION_AND_PRIVACY.md':'docs/BASELINE_INSTALLATION_AND_PRIVACY.md',
    'release/VEKTALE-I-PUBLIC-PREVIEW/docs/SDK.md':'docs/SDK.md',
    'release/VEKTALE-I-PUBLIC-PREVIEW/docs/API.md':'docs/API.md',
    'release/VEKTALE-I-PUBLIC-PREVIEW/windows/README.md':'windows/README.md',
    'release/PRODUCT_HUNT_LAUNCH.md':'launch/PRODUCT_HUNT_LAUNCH.md',
    'release/GITHUB_AND_HF_RELEASE_PACKAGE.md':'publication/GITHUB_AND_HF_RELEASE_PACKAGE.md',
    'ACCEPTANCE_REPORT.md':'evidence/ACCEPTANCE_REPORT.md',
    'THIRD_PARTY_NOTICES.md':'licensing/THIRD_PARTY_NOTICES.md',
    'OPEN_SOURCE_REGISTRY.md':'licensing/OPEN_SOURCE_REGISTRY.md',
    'release/VEKTALE-I-PUBLIC-PREVIEW/licensing/COMPONENT_INVENTORY.md':'licensing/COMPONENT_INVENTORY.md',
    'release/VEKTALE-I-PUBLIC-PREVIEW/licensing/OWNER_APPROVALS.md':'licensing/OWNER_APPROVALS.md',
    'release/VEKTALE-I-PUBLIC-PREVIEW/licensing/KNOWN_LIMITATIONS.md':'docs/KNOWN_LIMITATIONS.md',
    'release/VEKTALE-I-PUBLIC-PREVIEW/licensing/RELEASE_REVIEW.md':'licensing/RELEASE_REVIEW.md',
    'INKSCRIPT_SPEC.md':'docs/INKSCRIPT_SPEC.md',
    'SCENE_IR_SPEC.md':'docs/SCENE_IR_SPEC.md',
}.items():
    copy(src,dst)
# The mapping above includes distinct baseline copies of these same sources.
# Restore the current canonical copies after the dictionary's duplicate source keys.
copy('release/MODEL_AND_SYSTEM_CARD.md','docs/MODEL_AND_SYSTEM_CARD.md')
copy('release/INSTALLATION_AND_PRIVACY.md','docs/INSTALLATION_AND_PRIVACY.md')
for src,dst in {
    'release/VEKTALE-I-PUBLIC-PREVIEW/web':'web',
    'release/VEKTALE-I-PUBLIC-PREVIEW/android':'android',
    'release/VEKTALE-I-PUBLIC-PREVIEW/brain':'brain',
    'release/dist/huggingface':'huggingface',
    'release/dist/github':'github',
    'release/VEKTALE-I-PUBLIC-PREVIEW/research':'research',
    'release/VEKTALE-I-PUBLIC-PREVIEW/windows':'windows',
}.items():
    src_path, dst_path = ROOT/src, OUT/dst
    if src_path.resolve() == dst_path.resolve():
        continue
    if src_path.exists():
        shutil.copytree(src_path, dst_path, dirs_exist_ok=True)

# Include the local model/runtime manifest and developer-facing entry points.
for src,dst in {
    'vektale_brain/runtime-manifest.json':'brain/model-download-manifest.json',
    'README.md':'docs/PROJECT_README.md',
    'examples':'docs/examples',
    'release/ACCEPTANCE_LEDGER.md':'evidence/ACCEPTANCE_LEDGER.md',
}.items():
    src_path, dst_path = ROOT/src, OUT/dst
    if src_path.is_dir():
        shutil.copytree(src_path, dst_path, dirs_exist_ok=True)
    elif src_path.exists():
        dst_path.parent.mkdir(parents=True,exist_ok=True)
        shutil.copy2(src_path,dst_path)

landing = '''<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>VEKTALE I — Public Research Preview</title><style>body{font:16px/1.6 system-ui,sans-serif;max-width:900px;margin:3rem auto;padding:0 1.2rem;color:#182437}a{color:#1759a8}section{border-top:1px solid #ccd4df;padding:1rem 0}small{color:#536174}</style><h1>VEKTALE I</h1><p><b>Local-first structured video generation.</b> Public Research Preview by Rubbermach Research.</p><p>This is a frozen research preview, not a production-readiness claim. Neural planning and rendering availability differ by platform. No cloud inference is required.</p><section><h2>Applications</h2><ul><li><a href="web/index.html">Open browser-local studio</a> (desktop Chromium tested; optional model path and offline reuse have limitations; no iOS claim).</li><li><a href="windows/README.md">Windows setup</a> (wheel-based; no standalone .exe or installer).</li><li><a href="android/VEKTALE-I-public-preview-debug.apk">Download Android preview APK</a> <a href="android/README.md">(install and limitations)</a> (debug-signed; emulator evidence only).</li><li><a href="brain/vektale_brain-1.0.0-py3-none-any.whl">Download standalone Brain wheel</a> <a href="brain/README.md">(install, CLI, SDK and API)</a>.</li></ul></section><section><h2>Developers and research</h2><ul><li><a href="docs/MODEL_AND_SYSTEM_CARD.md">Model and system card</a></li><li><a href="docs/INKSCRIPT_SPEC.md">INKScript</a> and <a href="docs/SCENE_IR_SPEC.md">Scene IR</a></li><li><a href="research/TECHNICAL_REPORT_001.md">Rubbermach Research Technical Report 001</a></li><li><a href="evidence/ACCEPTANCE_LEDGER.md">Acceptance ledger and limitations</a></li><li><a href="licensing/THIRD_PARTY_NOTICES.md">Third-party notices</a> and <a href="licensing/RELEASE_REVIEW.md">release licensing review</a></li></ul></section><section><h2>Release status</h2><p>Not publicly uploaded. Redistribution of original project code requires owner approval. Bundled artifacts deliberately exclude model weights and FFmpeg. Review all licensing notes before redistribution.</p></section><small>VEKTALE I Public Research Preview · 29 November 2026</small></html>'''
(OUT/'index.html').write_text(landing,encoding='utf-8')

# Standalone publication HTML with proper Markdown tables and paginated print layout.
md=(OUT/'research/TECHNICAL_REPORT_001.md').read_text(encoding='utf-8')
body=MarkdownIt().render(md)
report='<!doctype html><html lang="en"><meta charset="utf-8"><title>Rubbermach Research Technical Report 001</title><style>body{font:11pt/1.55 Georgia,serif;max-width:900px;margin:2em auto;padding:0 24px;color:#17263b}h1{font-size:23pt;line-height:1.2}h2{font-size:15pt;break-after:avoid;margin-top:1.4em}h3{font-size:12pt;break-after:avoid}p,li{orphans:3;widows:3}table{border-collapse:collapse;width:100%;font-size:8.5pt;line-height:1.3;break-inside:auto}thead{display:table-header-group}tr{break-inside:avoid}th,td{border:1px solid #9ba8b7;padding:4px;vertical-align:top}pre{white-space:pre-wrap;overflow-wrap:anywhere;font:8pt/1.35 monospace;background:#f2f5f8;padding:8px}blockquote{border-left:3px solid #8294aa;padding-left:1em;color:#43536a}@page{size:A4;margin:17mm}@media print{body{max-width:none;margin:0;padding:0}}</style><body>'+body+'</body></html>'
(OUT/'research/TECHNICAL_REPORT_001.html').write_text(report,encoding='utf-8')
edge=Path(r'C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe')
if edge.exists():
    subprocess.run([str(edge),'--headless','--disable-gpu','--no-first-run','--no-pdf-header-footer',f'--print-to-pdf={OUT / "research/TECHNICAL_REPORT_001.pdf"}',(OUT/'research/TECHNICAL_REPORT_001.html').resolve().as_uri()],check=True,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
else:
    raise RuntimeError('No installed Chromium-based browser found to render required report PDF')
# Populate repository-shaped local mirrors after the report HTML/PDF are current.
repo=ROOT/'release/dist/github'
repo.mkdir(parents=True,exist_ok=True)
for stale in (repo/'brain/cli-failure.log', repo/'research/test.pdf'):
    stale.unlink(missing_ok=True)
shutil.copy2(OUT/'brain/vektale_brain-1.0.0-py3-none-any.whl',repo/'vektale_brain-1.0.0-py3-none-any.whl')
shutil.copy2(OUT/'licensing/brain-wheel.spdx.json',repo/'vektale-brain-1.0.0.spdx.json')
for source,target in [('brain','brain'),('web','web'),('android','android'),('windows','windows'),('docs','docs'),('research','research'),('evidence','evidence'),('licensing','licensing'),('launch','launch'),('examples','examples')]:
    src=OUT/source
    if src.exists(): shutil.copytree(src,repo/target,dirs_exist_ok=True)
shutil.rmtree(OUT/'github',ignore_errors=True)
shutil.copytree(repo,OUT/'github',dirs_exist_ok=True)
hf=ROOT/'release/dist/huggingface'
for source,target in [('docs/MODEL_AND_SYSTEM_CARD.md','SYSTEM_CARD.md'),('research/TECHNICAL_REPORT_001.md','TECHNICAL_REPORT_001.md')]:
    src=OUT/source
    if src.exists(): shutil.copy2(src,hf/target)
shutil.copytree(hf,OUT/'huggingface',dirs_exist_ok=True)
evidence_entries=[]
for p in sorted(OUT.rglob('*')):
    if p.is_file() and p.relative_to(OUT).as_posix().startswith(('examples/','screenshots/','web/evidence/')):
        rel=p.relative_to(OUT).as_posix()
        evidence_entries.append({'artifact':rel,'bytes':p.stat().st_size,'sha256':hashlib.sha256(p.read_bytes()).hexdigest()})
(OUT/'evidence/evidence-inventory.json').write_text(json.dumps(evidence_entries,indent=2)+'\n',encoding='utf-8')
entries=[]
for p in sorted(OUT.rglob('*')):
    if not p.is_file():
        continue
    rel=p.relative_to(OUT).as_posix()
    if rel in {'SHA256SUMS.txt','release-inventory.json'}:
        continue
    entries.append({'artifact':rel,'bytes':p.stat().st_size,'sha256':hashlib.sha256(p.read_bytes()).hexdigest()})
(OUT/'release-inventory.json').write_text(json.dumps({'release':'VEKTALE I Public Research Preview','created':'2026-11-29','publication_authorized':False,'files':entries},indent=2)+'\n',encoding='utf-8')
(OUT/'SHA256SUMS.txt').write_text(''.join(f"{x['sha256']}  {x['artifact']}\n" for x in entries),encoding='utf-8')
print(f'Packaged {len(entries)} files and report HTML/PDF into {OUT}',flush=True)
