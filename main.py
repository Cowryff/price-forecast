"""统一启动入口。

- 本地：python main.py  -> http://127.0.0.1:3000
- 平台/容器：按 PORT 环境变量监听 0.0.0.0
"""
import os

import uvicorn

if __name__ == "__main__":
    port = int(os.environ.get("PORT") or 3000)
    uvicorn.run("src.app:app", host="0.0.0.0", port=port, log_level="info")
