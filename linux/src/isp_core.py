"""GPL-3.0. Linux reconciliation adapted from Input Source Pro.

Pure policy: observations cannot overwrite newer intent during a selection;
focus generations invalidate every delayed effect from the previous context.
"""
from dataclasses import dataclass, field

MODES = ("global", "remember", "ko", "en", "ignore")


@dataclass
class Reconciler:
    desired: str = "en"
    default_mode: str = "global"
    rules: dict = field(default_factory=dict)
    remembered: dict = field(default_factory=dict)
    app: str = ""
    window: int | None = None
    generation: int = 0
    settling: bool = False

    def mode(self, app=None):
        return self.rules.get(self.app if app is None else app, self.default_mode)

    def focus(self, window, app):
        if (window, app) == (self.window, self.app):
            return None
        if self.app:
            self.remembered[self.app] = self.desired
        self.window, self.app = window, app
        self.generation += 1
        mode = self.mode()
        if mode == "ignore":
            self.settling = False
            return None
        if mode in ("ko", "en"):
            self.desired = mode
        elif mode == "remember":
            self.desired = self.remembered.get(app, self.desired)
        self.settling = True
        return self.generation

    def choose(self, source):
        assert source in ("ko", "en")
        self.desired = source
        self.generation += 1
        self.settling = True
        if self.app:
            self.remembered[self.app] = source
        return self.generation

    def observe(self, source):
        if source not in ("ko", "en") or self.settling:
            return False
        changed = source != self.desired
        self.desired = source
        if self.app:
            self.remembered[self.app] = source
        return changed

    def valid(self, generation):
        return generation == self.generation


def config_valid(value):
    if not isinstance(value, dict) or value.get("schema_version") != 1:
        raise ValueError("지원하지 않는 설정 형식입니다.")
    if value.get("default_mode", "global") not in ("global", "remember"):
        raise ValueError("기본 모드가 올바르지 않습니다.")
    rules = value.get("rules", {})
    if not isinstance(rules, dict) or len(rules) > 256:
        raise ValueError("앱 규칙은 256개까지 지원합니다.")
    for app, mode in rules.items():
        if not isinstance(app, str) or not app or len(app) > 256 or mode not in MODES:
            raise ValueError("앱 규칙이 올바르지 않습니다.")
    return value
