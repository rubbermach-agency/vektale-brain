"""Live probe: connected meme visual + audio discovery with short keyword queries."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from vektale.memes import MemeSDK

root = Path(__file__).resolve().parents[1] / "outputs" / "meme-cache"
sdk = MemeSDK(root, enabled=True, offline=False, user_agent="VEKTALE/1.0 (https://github.com/1jehuang/jcode)")
for query in sys.argv[1:] or ["volcano reaction", "cat surprised", "surprised cat"]:
    results = sdk.search(query, discover=True)
    remote = [a for a in results if a.kind == "remote"]
    print(f"VISUAL {query!r}: {len(results)} results, {len(remote)} remote")
    for asset in remote[:3]:
        rights = sdk.review_provider_asset(asset)
        print("   ", asset.provider, asset.title[:60], asset.license, "rights_ok" if rights else "rights_rejected")
for query in ["cartoon boing", "surprise gasp", "laugh"]:
    try:
        audio = sdk.search_audio(query, discover=True)
        print(f"AUDIO {query!r}: {len(audio)}", [(getattr(a, 'title', '')[:40], getattr(a, 'license', '')) for a in audio[:3]])
    except Exception as exc:
        print(f"AUDIO {query!r}: error {type(exc).__name__}: {exc}")
