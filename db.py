"""프로젝트 전용 PostgreSQL(포트 5433)을 켜고 끈다. PC에 설치된 PostgreSQL 17을 쓰되 데이터 폴더는 .pgdata로 따로 둔다.

    python db.py start | stop
"""
import os
import subprocess
import sys
from pathlib import Path

BIN = Path(os.environ.get("PG_BIN", r"C:\Program Files\PostgreSQL\17\bin"))
DATA = Path(__file__).parent / ".pgdata"

if __name__ == "__main__":
    # 출력을 이어받으면 서버가 살아 있는 동안 이 명령이 끝나지 않아 버린다
    cmd = [BIN / "pg_ctl", "-D", DATA, "-w", "-l", DATA / "server.log", sys.argv[1]]
    sys.exit(subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode)
