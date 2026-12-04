巨鲸 BTC 持仓方向监控 - Python 版（GitHub Actions 0 元部署）

本目录就是一个完整仓库，整体上传到 GitHub 即可。文件说明：
  monitor.py                      核心脚本（逻辑等价于你的网页版）
  requirements.txt                依赖（只有 requests）
  state.json                      「上次方向」记忆文件（自动生成/回写，先放 {} 占位）
  .github/workflows/monitor.yml   定时任务：每 5 分钟跑一轮

[一] 本地先测一次（验证能不能跑通）
在 monitor.py 所在目录，终端里执行：
  pip install -r requirements.txt
  # Windows 设置环境变量（PowerShell 用 $env:，cmd 用 set）：
  set PUSH_TOKEN=你的PushPlus_token
  # 或 Server酱用户：
  set PUSH_PROVIDER=serverchan
  set PUSH_TOKEN=你的SCKEY
  python monitor.py --once
看到打印出「BTC 现价」和监控信息即可。想验证推送，可临时把地址换成一个确有 BTC 仓的地址。

[二] 部署到 GitHub Actions（关电脑也运行）
1. GitHub 新建仓库（Public 完全免费），把本目录所有文件（含 .github 隐藏目录）上传或 push。
2. 仓库 Settings -> Secrets and variables -> Actions -> New repository secret，添加：
   PUSH_TOKEN        你的 PushPlus token 或 Server酱 SendKey（必填）
   PUSH_PROVIDER     pushplus 或 serverchan（不填默认 pushplus）
   TRACKED_ADDRESSES 可选。不填就用脚本里写死的两个地址；要改就填 JSON，例：
   [{"label":"巨鲸A","address":"0x7fda..."},{"label":"巨鲸B","address":"0xfc66..."}]
3. Actions 页 -> 左侧 BTC Whale Monitor -> Run workflow 手动跑一次，看日志有无价格/方向输出。
4. 之后每 5 分钟自动运行；方向一翻转，微信就收到推送，电脑关不关都生效。

[三] 原理与注意点
- 方向记忆：脚本把每个地址「上一次的多/空」存进 state.json。某轮平到 0 不会覆盖
  记忆，所以「多->0->空」这种先平后反手也能被识别为方向改变并报警（和网页版一致）。
- GitHub Actions 是无状态的，靠 monitor.yml 里「Commit state back」那一步把变化后的
  state.json 用 git 提交回仓库，下次运行再 checkout 回来，从而实现跨次记忆。
  这需要给 workflow 开 contents: write 权限（已在 yml 中配置）。
- 首次运行只是建立基线，不会报警；从第二轮起方向翻转才推送。
- Actions 定时不保证准点，可能延迟几分钟；对「方向翻转报警」足够。
- 公开仓库 Actions 不限时长；私有仓库每月 2000 分钟可能不够，建议用 Public 仓库，
  密钥只放 Secrets，脚本本身不含敏感信息即可公开。
