"""Resolve local authoring inputs without requiring the default Steam library."""
import json
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


UNIT_SOURCES = (
    "GameData/Generated/Gameplay/TacticalUnits.ndf",
    "GameData/Generated/Gameplay/Gfx/UniteDescriptor.ndf",
)


def template_root():
    current = ROOT / 'artifacts/modgen-template'
    old = ROOT / 'artifacts/modgen-201602-template'
    return old if not current.exists() and old.is_dir() else current


def tactical_units(template=None):
    """Prefer the current catalog if a mixed workspace still contains old files."""
    root = Path(template) if template is not None else template_root()
    for name in UNIT_SOURCES:
        if (root / name).is_file():
            return root / name
    raise FileNotFoundError(f'No tactical unit catalog under {root}')


def game_root():
    explicit = os.environ.get('WARNO_GAME_ROOT')
    if explicit:
        return Path(explicit).expanduser().resolve()
    receipt = template_root() / 'agf-template-receipt.json'
    if receipt.is_file():
        data = json.loads(receipt.read_text(encoding='utf-8'))
        archive = Path(data['source'])
        if archive.name == 'base.zip' and archive.parent.name == 'ModData' and archive.parent.parent.name == 'Mods':
            return archive.parent.parent.parent.resolve()
        raise ValueError('Prepared game-template receipt has an unexpected source path')
    return Path('C:/Program Files (x86)/Steam/steamapps/common/WARNO')


def compatibility_root():
    current = ROOT / 'artifacts/compatibility'
    historical = ROOT / 'artifacts/full-campaign-work/RedLine1989-v12'
    return current if current.exists() or not historical.exists() else historical
