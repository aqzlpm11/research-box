"""Chrome playback of temporary synthetic audio. FFmpeg optional for compressed samples."""
import base64
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
from unittest.mock import patch
import uuid


def main():
    executable = shutil.which("playwright-cli")
    if not executable:
        raise SystemExit("Install playwright-cli and Chrome")
    env = os.environ.copy()
    session = "-s=audio" + uuid.uuid4().hex[:10]
    with tempfile.TemporaryDirectory() as tmp, patch.dict(
            os.environ, HOME=tmp, USERPROFILE=tmp, RESEARCH_BOX_DATA_DIR="", RESEARCH_BOX_IMPORT_DIR=""):
        from .test_audio import Audio, samples
        case = Audio()
        case.setUp()

        def cli(*args):
            p = subprocess.run([executable, session, *args], cwd=tmp, env=env, timeout=90,
                               capture_output=True, encoding="utf8", errors="replace")
            if p.returncode or "### Error" in p.stdout:
                raise RuntimeError(p.stdout + p.stderr)

        try:
            _, files = samples(case)
            raw = Path(files["audio/440.wav"]).read_bytes()
            rev = 4
            if shutil.which("ffmpeg"):
                for ext, codec in (("mp3","libmp3lame"),("flac","flac"),("ogg","libvorbis"),("opus","libopus")):
                    path = case.source/("tone."+ext)
                    subprocess.run(["ffmpeg","-loglevel","error","-i",files["audio/440.wav"],
                                    "-c:a",codec,str(path)],check=True)
                    case.send("attach",target="E002",rev=rev,name=ext,type="audio",save=True,location=str(path))
                    rev += 1
                    result = case.harness.rpc("tools/call",dict(name="show",arguments=dict(
                        id="E002",rev=rev,item=rev-1)))["result"]["content"][1]
                    case.assertEqual(result["type"],"audio")
                    case.assertEqual(base64.b64decode(result["data"]),path.read_bytes())
            other = Path(files["audio/660.wav"]).read_bytes()
            shutil.rmtree(case.source)
            shutil.copyfile(Path(__file__).with_name("audio.browser.js"),Path(tmp)/"audio.js")
            cli("open",f"http://127.0.0.1:{case.harness.port}/#records/E002","--browser=chrome")
            try:
                cli("run-code","--filename=audio.js")
                case.assertEqual((Path(tmp)/"saved.wav").read_bytes(),raw)
                case.assertEqual((Path(tmp)/"attachment.wav").read_bytes(),other)
                case.assertEqual(case.inbox()[0]["anchor"]["kind"],"audio")
                case.send("report",target="E002",rev=rev,item=1,markdown="移除引用")
                (Path(tmp)/"history.js").write_text("""async page=>{
                  page.setDefaultTimeout(6000);
                  await page.reload();
                  await page.locator('.q-changed').click();
                  await page.getByText('查看原版',{exact:true}).first().click();
                  const old=page.locator('dialog[open] .sound[data-path="audio/440.wav"]').last();
                  await old.waitFor();
                  if(await old.locator('audio').count())throw Error('autoplay');
                  const event=page.waitForEvent('download');
                  await old.getByText('下载原件').click();
                  await (await event).saveAs('history.wav');
                }""",encoding="utf8")
                cli("goto",f"http://127.0.0.1:{case.harness.port}/#records/E002")
                cli("run-code","--filename=history.js")
                case.assertEqual((Path(tmp)/"history.wav").read_bytes(),raw)
                print("Audio playback, seek, switch, comment, history and download passed",rev-4,"compressed formats")
            finally:
                cli("close")
        finally:
            case.tearDown()
            case.doCleanups()


if __name__ == "__main__":
    main()
