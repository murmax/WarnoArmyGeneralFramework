"""Retain the campaign's Soviet reserve ZU-23-2 after its removal in 217301."""
from .game_paths import tactical_units
from .ndfsource import export_block

RESERVE = 'DCA_ZU_23_2_Reserve_SOV'
GROUND = 'DCA_ZU_23_2_nonPara_SOV'
GUID = '47dc7b83-37ca-4fd5-ad90-bd767b03620f'


def restore_reserve_aa(project, packs):
    if not any(pack['unit'] == RESERVE for pack in packs):
        return False
    path = tactical_units(project)
    text = path.read_text('utf-8')
    if f'export Descriptor_Unit_{RESERVE} ' in text:
        return False
    if GUID in text or 'Capacite_reserviste' not in text:
        raise ValueError('Reserve AA template identity or capability changed')
    block = export_block(text, 'Descriptor_Unit_' + GROUND, 'TEntityDescriptor')
    if 'TCapaciteModuleDescriptor' in block:
        raise ValueError('Unexpected base ZU-23-2 capabilities')
    # Reuse the current weapon, model, UI resources, transport animation and orders.
    for old, new in [
        ('Descriptor_Unit_' + GROUND + ' is', 'Descriptor_Unit_' + RESERVE + ' is'),
        ('27c02ca3-6670-4ae3-9101-7cd12d34d7d7', GUID),
        ("'Unit_" + GROUND + "'", "'Unit_" + RESERVE + "'"),
        ('"UNITE_' + GROUND + '"', '"UNITE_' + RESERVE + '"'),
        ('Resource_CommandPoints, 30)', 'Resource_CommandPoints, 25)'),
        ('        TProductionModuleDescriptor', '''        TCapaciteModuleDescriptor
        (
            DefaultSkillList = [$/GFX/EffectCapacity/Capacite_reserviste,]
        ),
        TProductionModuleDescriptor'''),
    ]:
        if block.count(old) != 1:
            raise ValueError('Unexpected ZU-23-2 source field: ' + old)
        block = block.replace(old, new)
    with path.open('ab') as stream:
        stream.write(('\n' + block + '\n').encode('utf-8'))
    return True



def verify_reserve_aa(graph):
    entities = graph['objects']
    key, = [idx for idx, path in graph['exports'].items()
            if path == '$/GFX/Unit/Descriptor_Unit_' + RESERVE]
    fields = {p['property_name']: p['value'] for p in entities[key]['properties']}
    if fields['DescriptorId']['value_hex'] != GUID.replace('-', ''):
        raise ValueError('Reserve ZU-23-2 descriptor identity changed')
    modules = [entities[item['object_id']] for item in fields['ModulesDescriptors']['items']
               if 'object_id' in item]
    props = {module['class']: {p['property_name']: p['value'] for p in module['properties']}
             for module in modules}
    skills = props['TCapaciteModuleDescriptor']['DefaultSkillList']['items']
    if [item['value'] for item in skills] != ['$/GFX/EffectCapacity/Capacite_reserviste']:
        raise ValueError('Reserve ZU-23-2 skill mismatch')
    cost = props['TProductionModuleDescriptor']['ProductionRessourcesNeeded']['items']
    if {p['key']['value'].split('/')[-1]: p['value']['value'] for p in cost} != {
            'Resource_CommandPoints': 25, 'Resource_Tickets': 2}:
        raise ValueError('Reserve ZU-23-2 production cost mismatch')
    values = props['TStrategicDataModuleDescriptor']
    if [values[k]['value'] for k in ('UnitAttackValue', 'UnitDefenseValue', 'UnitBonusXpPerLevelValue')] != [18, 36, 1]:
        raise ValueError('Reserve ZU-23-2 strategic value mismatch')
