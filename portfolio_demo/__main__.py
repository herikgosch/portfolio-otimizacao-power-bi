import json
from pathlib import Path
from .graph import audit

if __name__ == '__main__':
    scenario = json.loads(Path(__file__).with_name('scenario.json').read_text(encoding='utf-8'))
    print(json.dumps(audit(**scenario), ensure_ascii=False, indent=2))
