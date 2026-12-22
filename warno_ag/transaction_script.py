"""Translate the authored 201602 intermediate graph for the transaction loader."""
import struct

from .strategic_map_contract import DEFAULT_REGION, validate_battleground_region
from .cndf import decode, encode_objects, encode_strings, rebuild_sections

TAGS = {'TGDTagPosition', 'TGDTagUnitGroup', 'TGDTagDetecteur'}
COMPARE = 'TGDOperatorIntegerCompare'
INTEGER = 'TGDVariableInteger'
RENAME = {'TGDDescriptorLaunchEffetStandard': 'TGDDescriptorLaunchEffetMap'}


def migrate_script(raw, *, region=DEFAULT_REGION):
    validate_battleground_region(region)
    doc, graph = decode(raw)
    classes = [RENAME.get(name, name) for name in graph['classes']]
    if len(set(classes)) != len(classes):
        raise ValueError('Mixed legacy and modern script classes')
    objects = graph['objects']
    extra = _silent_dialogs(doc, graph, classes)
    _register_region(graph, classes, extra, region)
    count = len(objects)
    fields = {}

    def field(owner, name, value):
        key = owner, name
        return dict(property_id=fields.setdefault(key, len(fields)), value=value)

    for index in range(count):
        obj = objects[index]
        cls = classes[obj['class_id']]
        props = obj['properties']
        by_name = {p['property_name']: p['value'] for p in props}
        if cls in TAGS:
            if set(by_name) != {'GUID1', 'GUID2', 'GUID3', 'GUID4'}:
                raise ValueError('Unsupported legacy tag layout')
            guid = struct.pack('>4i', *(by_name[f'GUID{n}']['value'] for n in range(1, 5)))
            obj['properties'] = [field(cls, 'GameDesignAddonId',
                                       dict(type_id=26, reference_prefix=False, value_hex=guid.hex()))]
            continue
        if cls == COMPARE and 'Variable' not in by_name:
            # Literal comparisons now take a nested TGDVariableInteger.
            # When both fields existed the variable already took priority.
            value = by_name.get('Value', dict(type_id=2, reference_prefix=False, value=0))
            variable = dict(type_id=0xbbbbbbbb, reference_prefix=True,
                            object_id=len(objects), class_id=classes.index(INTEGER))
            objects.append(dict(id=len(objects), class_id=variable['class_id'],
                                properties=[field(INTEGER, 'Value', value)]))
            by_name['Variable'] = variable
        if cls == COMPARE:
            by_name.pop('Value', None)
        if cls == 'TGDDescriptorGereObjectif' and by_name.get('BonusScoreMission', {}).get('value') == 0:
            del by_name['BonusScoreMission']
        if len(props) != len({p['property_name'] for p in props}):
            raise ValueError('Duplicate legacy script field')
        obj['properties'] = [field(cls, name, value) for name, value in by_name.items()]
    prop = b''.join(encode_strings([name]) + struct.pack('<I', classes.index(owner))
                    for owner, name in fields)
    chunk = next(section for section in doc.sections if section.name == 'CHNK')
    result = rebuild_sections(doc, {**extra, 'CLAS': encode_strings(classes), 'PROP': prop,
                                    'CHNK': doc.full_data[chunk.offset:chunk.offset+4] + struct.pack('<I', len(objects)),
                                    'OBJE': encode_objects(objects)})
    _, check = decode(result)
    if len(check['objects']) != len(objects):
        raise ValueError('Incomplete transaction migration')
    return result



def _register_region(graph, classes, sections, region):
    """217301 needs a tactical pool before starting the first strategic turn."""
    objects = graph['objects']
    root = next((i for i, v in graph['exports'].items() if v == '$/GDScript/RootDescriptor'), None)
    if root is None:
        return

    def value(index, key):
        return next(v['value'] for v in objects[index]['properties'] if v['property_name'] == key)

    sequence = value(root, 'EffetMap')['object_id']
    actions = value(sequence, 'SubActions')
    kinds = [classes[a['class_id']] for a in actions['items']]
    cls = 'TGDDescriptorSetBattlegroundRegion'
    if kinds.count(cls) > 1:
        raise ValueError('Duplicate battleground region in opening sequence')
    if cls in kinds:
        index = actions['items'][kinds.index(cls)]['object_id']
        if value(index, 'RegionName')['value'] != region:
            raise ValueError('Existing battleground region conflicts with campaign profile')
        return
    position = kinds.index('TGDDescriptorLoadingDone') + 1
    if cls not in classes:
        classes.append(cls)
    strings = graph['strings']
    if region not in strings:
        strings.append(region)
    sections['STRG'] = encode_strings(strings)
    actions['items'].insert(position, dict(type_id=0xbbbbbbbb, type='obj_ref',
                                    reference_prefix=True, class_id=classes.index(cls),
                                    object_id=len(objects)))
    actions['length'] = len(actions['items'])
    objects.append(dict(id=len(objects), class_id=classes.index(cls), properties=[
        dict(property_name='RegionName', value=dict(type_id=7, type='strg_ref',
             reference_prefix=False, index=strings.index(region)))]))


def _silent_dialogs(doc, graph, classes):
    from .bruderkrieg import _reference_table_sections
    objects = graph['objects']
    def props(obj):
        return {p['property_name']: p['value'] for p in obj['properties']}
    dialogs = []
    for obj in objects:
        parts = props(obj).get('TextComponentsToFill')
        if parts and parts['items']:
            dialogs.append([props(objects[p['object_id']])['LocalizedText'] for p in parts['items']])
    if not dialogs:
        return {}
    db, = (obj for obj in objects if obj['class'] == 'TCutsceneDescriptorDatabase')
    values = props(db)['CutsceneDescriptorList']
    voiced = {props(objects[r['object_id']])['Key']['value_hex'] for r in values['items']}
    keys = {texts[0]['value_hex']: texts[0] for texts in dialogs
            if not any(t['value_hex'] in voiced for t in texts)}
    if not keys:
        return {}
    imports = dict(graph['imports'])
    settings = '$/SoundSettings/Dialog_SoundSettings'
    idx = next((i for i, path in imports.items() if path == settings), len(imports))
    imports[idx] = settings
    silence = 'GameData:/Assets/Sounds/Solo/silence_5s.ogg'
    strings = graph['strings']
    if silence not in strings:
        strings.append(silence)

    def append(cls, **fields):
        index = len(objects)
        cid = classes.index(cls)
        objects.append(dict(id=index, class_id=cid,
                            properties=[dict(property_name=k, value=v) for k, v in fields.items()]))
        return dict(type_id=0xbbbbbbbb, type='obj_ref', reference_prefix=True,
                    object_id=index, class_id=cid)

    stream = append('TSoundStream', FileName=dict(type_id=28, type='file_strg_ref',
                    reference_prefix=False, index=strings.index(silence)))
    sound = append('TSoundDescriptor', SoundSettings=dict(type_id=0xaaaaaaaa,
                   type='trans_ref', reference_prefix=True, index=idx),
                   TheSoundStream=stream, Filter=dict(type_id=2, type='int32',
                   reference_prefix=False, value=1))
    for key in keys.values():
        values['items'].append(append('TCutsceneDescriptor', Key=key, DefaultSoundDescriptor=sound))
    values['length'] = len(values['items'])
    return {**_reference_table_sections(doc, imports), 'STRG': encode_strings(strings)}
