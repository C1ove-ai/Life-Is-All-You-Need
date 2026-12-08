import argparse
import sys
import webbrowser
from pathlib import Path
from urllib.parse import urlsplit

from .provider import ModelError, http_clients
from .server import make_server
from .service import Interviews
from .store import Store


def main():
    parser = argparse.ArgumentParser(description="工作交接访谈 · 本机工作台")
    parser.add_argument("--port", type=int, default=8765, help="本机端口，默认 8765")
    parser.add_argument("--data-dir", type=Path, default=Path(__file__).resolve().parents[1] / "data",
                        help="访谈数据库所在目录")
    parser.add_argument("--open", action="store_true", help="启动后打开浏览器")
    args = parser.parse_args()
    try:
        interview, maker, benchmark = http_clients()
        store = Store(args.data_dir / "interviews.sqlite3")
        info = dict(configured=bool(interview.model), host=urlsplit(interview.url).netloc,
                    interviewer=interview.model, maker=maker.model, benchmark=benchmark.model)
        server = make_server(Interviews(store, interview, maker, benchmark), args.port, info)
    except (OSError, ModelError) as exc:
        parser.exit(1, f"启动失败。{exc}\n")
    url = f"http://127.0.0.1:{server.server_port}/"
    print(f"工作交接访谈  {url}\n记录目录  {args.data_dir.resolve()}\n按 Ctrl+C 关闭。", flush=True)
    if not interview.model:
        print("尚无默认模型。打开工作台右上角的“模型设置”即可连接模型。", file=sys.stderr)
    if args.open:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
