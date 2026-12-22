"""Produce scenario registration with the installed WARNO compiler."""
from pathlib import Path
import re
import uuid

from .campaign_identity import campaign_identity
from .deployment import default_mod_parent


def source_files(compiled):
    identity = campaign_identity(compiled)
    sc = identity['scenario']
    name = compiled['adapter']['strategic_map']['map_name']
    if not re.fullmatch(r'[A-Za-z0-9_]+', name):
        raise ValueError('Unsafe strategic map identifier')
    source = f"""{sc} is Scenario
(
    GUID = GUID:{{{uuid.UUID(hex=identity['guid'])}}}
    ScenarioDirectory = '{sc}'
    LevelBuildDirectory = '{name}'
    Category = 'CampagneStrat'
)
"""
    # Geometry, trophy data and script objects are emitted directly as
    # transactions by the graph compiler. Only the loader is authored in NDF.
    files = {f'{sc}/{n}': b'// AGF campaign\n' for n in
             ('MapPack.ndf', 'RuntimeLoader.ndf', 'Trophy.ndf', 'Scripting/EffetMap.ndf')}
    files[f'{sc}/Scenario.ndf'] = source.encode('ascii')
    return files


def generate(game, compiled, destination, run):
    source = default_mod_parent().parent / 'Scenario'
    name = campaign_identity(compiled)['scenario']
    files = source_files(compiled)
    folder = source / name
    if folder.exists():
        existing = {p.relative_to(source).as_posix(): p.read_bytes()
                    for p in folder.rglob('*') if p.is_file()}
        if {k: v.replace(b'\r\n', b'\n') for k, v in existing.items()} != files:
            raise ValueError(f'Local scenario sources differ, refusing to overwrite {folder}')
    else:
        for rel, content in files.items():
            path = source / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open('xb') as f:
                f.write(content)
    return run(Path(game) / 'Tools', destination, 'scenario-generation',
               [game / 'WARNO.exe', 'CommonData:Clusters/Bootstrap/ClusterBootstrapGeneration.ndf',
                '-headless', '-uselocaldata'])
