import hashlib
import json
import time


class BudgetExceeded(Exception):
    pass


class Budget:
    def __init__(self, settings):
        self.settings = settings
        self.started = time.monotonic()
        self.tools = 0
        self.tokens = 0
        self.seen = set()

    @property
    def remaining(self):
        return max(0, self.settings.max_seconds - (time.monotonic() - self.started))

    def check(self):
        if self.remaining <= 0:
            raise BudgetExceeded('time_limit')
        if self.tokens >= self.settings.max_tokens:
            raise BudgetExceeded('token_limit')

    def tool(self, name, arguments):
        self.check()
        if self.tools >= self.settings.max_tools:
            raise BudgetExceeded('tool_limit')
        key = hashlib.sha256(json.dumps([name, arguments], sort_keys=True, ensure_ascii=False).encode()).hexdigest()
        if key in self.seen:
            raise BudgetExceeded('duplicate_tool_call')
        self.seen.add(key)
        self.tools += 1
