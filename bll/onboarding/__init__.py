"""新手引导（2026-10-11 用户：「第一次打开应用的时候会有小助手告诉他们每个功能在哪里，点进功能里会有小助手
告诉他们具体怎么用……只有初次使用的用户会看到指引，不要让老用户被这些引导打扰」）。

- `tour.py`：文案（`config/prompt_tour.md`）的读法——界面气泡与明言AI 的 `app_guide` 工具读的是同一份；
- `seen.py`：谁看过了（按这台机器 + 这个账号记在 ui.yaml 的 `onboarding` 段）、老机器升级那一次怎么标、
  测试 / 自检的总开关 `AUTO`。

纯 bll、零 Qt。气泡本身在 `ui/widgets/coach_mark.py`，什么时候冒在 `activity/tour_controller.py`。
"""
