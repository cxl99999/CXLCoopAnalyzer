"""Read replay-native Brutal+ indexes and conservative tracker evidence.

The one-based retry order comes from starcoop.sc2mod's Mutators UserData.
Official LibCOMI reads only player one's four retry slots when the first
index is positive. Tracker events identify observed effects in standard
co-op. Callers can join a replay identity to Blizzard's final score or
apply the verified random-pool limits for explicitly recognized dependencies.
"""
import hashlib
import logging
import re
from pathlib import Path


READER_VERSION = 5

# Reserved/unused original entries must stay in place: removing one shifts IDs.
RETRY_NAMES = (
    'Random', 'Walking Infested', 'Outbreak', 'Darkness', 'Time Warp',
    'Speed Freaks', 'Mag-nificent', 'Mineral Shields', 'Barrier', 'Avenger',
    'Evasive Maneuvers', 'Scorched Earth', 'Lava Burst', 'Self Destruction',
    'Aggressive Deployment', 'Alien Incubation', 'Laser Drill', 'Long Range',
    'Shortsighted', 'Mutually Assured Destruction', 'We Move Unseen', 'Nap Time',
    'Slim Pickings', 'Concussive Attacks', 'Stone Zealots', 'Just Die!',
    'Temporal Field', 'Void Rifts', 'Twister', 'Orbital Strike', 'Purifier Beam',
    'Blizzard', 'Fear', 'Photon Overload', 'Minesweeper', 'Chaos Studios',
    'Void Reanimators', 'Going Nuclear', 'Life Leech', 'Power Overwhelming',
    'Micro Transactions', 'Missile Command', 'Vertigo', 'Undying Evil',
    'Polarity', 'Transmutation', 'Afraid of the Dark', 'Trick or Treat',
    'Turkey Shoot', 'Sharing Is Caring', 'Diffusion', 'Black Death',
    'Eminent Domain', 'Gift Exchange', 'Naughty List', 'Extreme Caution',
    'Insubordination', 'Heroes from the Storm', 'Inspiration', 'Hardened Will',
    'Fireworks', 'Lucky Envelopes', 'Sluggishness', 'Double-Edged',
    'Fatal Attraction', 'Propagators', 'Moment Of Silence', 'Kill Bots',
    'Boom Bots',
)

UNIT_FACTORS = {
    'MutatorPropagator': 'Propagators',
    'MutatorVoidRift': 'Void Rifts',
    'MutatorBoomBot': 'Boom Bots',
    'MutatorBoomBotHelper': 'Boom Bots',
    'MutatorPurifierBeam': 'Purifier Beam',
    'MutatorStormCloud': 'Blizzard',
    'MutatorTornado': 'Twister',
    'MutatorVoidReanimator': 'Void Reanimators',
    'MutatorLaserDrill': 'Laser Drill',
    'MutatorCloakedMine': 'Mag-nificent',
    'MutatorSpiderMine': 'Minesweeper',
    'MutatorSpiderMineBurrowed': 'Minesweeper',
    'MutatorMineralCrystal': 'Slim Pickings',
    'MutatorMissileStandard': 'Missile Command',
    'MutatorMissileNuke': 'Missile Command',
    'MutatorMissilePointDefense': 'Missile Command',
    'MutatorMissileSplitter': 'Missile Command',
    'MutatorMissileSplitterChild': 'Missile Command',
    'MutatorMurderBot': 'Kill Bots',
    'MutatorDeathBot': 'Kill Bots',
    **{'MutatorAmon' + hero: 'Heroes from the Storm' for hero in
       ('Raynor', 'Tychus', 'Dehaka', 'Karax', 'Nova', 'Zagara', 'Zeratul', 'Artanis', 'Kerrigan')},
}

# Gift Exchange also creates MutatorKillBot and MutatorNaturalGas50. Neither
# unit alone identifies a factor. WidowMakerStrongerMines is a campaign tech.
UPGRADE_FACTORS = {
    'MutatorJustDie': 'Just Die!',
    'MutatorLongRange': 'Long Range',
    'MutatorShortSighted': 'Shortsighted',
}

# SHA-256 of the concatenated 32-byte digests in the eleven replay dependency
# handles, in order. The two StarCoop packages share the allocator and catalog.
# The following official map packages have no mutator pool or trigger overrides.
VERIFIED_CHAINS = frozenset((
    '098f29ddb9d72a1ae74215c87a3f02fe6cdda203ff64dff69efe038d4e2ca2dc',
    'ca2aafda09d7e42f29a37f92cdee1edcd7d35b14580644c4edd4e4df7a993774',
    '2f1738df45a08ac7c1febb7f43d66d11e11262dd53b0e67ed8ed12b34289911e',
    '190d6e847012770db9bb788dd5526af8e7bd5ff0596afa3bbfe8a9a32caa4d9b',
    '1327b405d488f284a411dbbae0ffb6ba153e705d501f4cda82b77fe79dcf7306',
    '7aed89013601cec296576b33cc3b3e10e7f2d48245677c847de0db08e4c066e5',
    '52b6bc1d21e982a219d10b77740eea5b89055bad4e06c95c34312830aa36f51a',
    '58f0e9aeac347e6a7aaaf9456fffa76094f010251bec6a5d33afb152180a89c3',
    '189a86a2c2dfb6cf1caf000444f3f23511714226eeefccf67a554d68f1a1ae61',
    'e61ec3c827040aa261bd6887d8847124fe67ce8f6b9dc71be2bcff6baae43e97',
    '2cc4089c8d0c93acbf0b046b75430bfb2000c45f1face94a389e890af8c7aa56',
    'f3a917904e49cdccbc7339d0f488e0b5ab47f823ce33b93b05a41e21eba42e0d',
    'ea57efc172a6dfd0bfd89c160ebc779b84999ddfba718bf6ab6ffc7c32b05f3b',
    'c8a0aa4a88ba5ecf6d5006fc3c2d78a771e002c669ac89c4ffe24370608e43a5',
    '3b9003f19437c8e52fa4eb6e9c3a489260540afb283ae773a28f78f65b748b0e',
    '1c5e14a49db3a1cb90ce9c56c6518216a9129307d225f20354dcb540397c0d98',
))


def _pool_proof(init):
    lobby = init['m_syncLobbyState']
    slots = lobby['m_lobbyState']['m_slots']
    if not slots or not isinstance(slots[0], dict):
        return None
    level = slots[0].get('m_brutalPlusDifficulty')
    description = lobby.get('m_gameDescription')
    if not isinstance(description, dict) or not isinstance(description.get('m_gameOptions'), dict):
        return None
    options = description['m_gameOptions']
    retry = slots[0].get('m_retryMutationIndexes')
    if (type(level) is not int or not 1 <= level <= 6
            or not isinstance(retry, (tuple, list)) or len(retry) != 4
            or any(type(index) is not int or index != 0 for index in retry)
            or description.get('m_isBlizzardMap') is not True
            or description.get('m_hasExtensionMod') is not False
            or description.get('m_hasNonBlizzardExtensionMod') is not False
            or options.get('m_battleNet') is not True or options.get('m_amm') is not True):
        return None
    handles = description.get('m_cacheHandles') or []
    if (not isinstance(handles, (list, tuple)) or len(handles) != 11
            or any(not isinstance(h, bytes) or len(h) != 40
                                    or h[:4] != b's2ma' for h in handles)):
        return None
    chain = hashlib.sha256(b''.join(h[8:] for h in handles)).hexdigest()
    if chain in VERIFIED_CHAINS:
        return dict(level=level, starcoop_sha256=handles[8][8:].hex(),
                    map_sha256=handles[-1][8:].hex(), dependency_chain_sha256=chain)
    return None


def _retry_factors(init):
    """Read P1's four slots. Other players' copies are diagnostic evidence."""
    slots = init['m_syncLobbyState']['m_lobbyState']['m_slots']
    if not isinstance(slots, (list, tuple)):
        raise ValueError('Invalid replay lobby slots')
    evidence, warnings, first = [], [], []
    for number, slot in enumerate(slots):
        indexes = slot.get('m_retryMutationIndexes', []) if isinstance(slot, dict) else None
        if (not isinstance(indexes, (list, tuple))
                or indexes and len(indexes) != 4
                or any(type(index) is not int or index < 0 for index in indexes)):
            warnings.append('invalid_retry_indexes' if number == 0 else 'invalid_secondary_retry_indexes')
            continue
        selected = [index for index in indexes if index]
        if not selected:
            continue
        evidence.append({'type': 'retry_indexes', 'slot': number,
                         'indexes': list(indexes)})
        if number == 0:
            if indexes[0] > 0:
                first = selected
            else:
                warnings.append('player_one_has_no_retry_indexes')
        elif first and first != selected:
            warnings.append('conflicting_retry_slots')
        elif not first:
            warnings.append('player_one_has_no_retry_indexes')
    if len(set(first)) != len(first):
        warnings.append('duplicate_retry_indexes')
    if any(index <= 1 or index > len(RETRY_NAMES) for index in first):
        warnings.append('unknown_or_random_retry_index')
    valid = not any(w in warnings for w in ('duplicate_retry_indexes', 'unknown_or_random_retry_index'))
    names = [RETRY_NAMES[index - 1] for index in first] if valid else []
    return names, first, evidence, list(dict.fromkeys(warnings))


def _tracker_factors(events):
    names, evidence, seen = [], [], set()
    polarity = set()
    darkness = set()
    non_humans = {0, *range(3, 16)}
    for event in events:
        event_name = event.get('_event', '')
        if event_name == 'NNet.Replay.Tracker.SUpgradeEvent':
            upgrade = event.get('m_upgradeTypeName')
            if isinstance(upgrade, bytes):
                upgrade = upgrade.decode('utf-8', errors='replace')
            player = event.get('m_playerId')
            loop = event.get('_gameloop')
            count = event.get('m_count')
            if loop != 0 or count != 1:
                continue
            if (upgrade, player) in (('MutatorIsPlayer1', 1), ('MutatorIsPlayer2', 2)):
                polarity.add(player)
                if polarity == {1, 2} and 'Polarity' not in seen:
                    seen.add('Polarity')
                    names.append('Polarity')
                    evidence.append(dict(type='tracker_upgrade_group', mutator='Polarity',
                                         upgrades=['MutatorIsPlayer1', 'MutatorIsPlayer2'],
                                         owners=[1, 2], loop=0, count=1))
                continue
            if upgrade == 'NoSnapshots':
                darkness.add(player)
                continue
            factor = UPGRADE_FACTORS.get(upgrade)
            if (factor and factor not in seen and isinstance(player, int)
                    and (3 <= player <= 15 if upgrade == 'MutatorJustDie' else player in (1, 2))):
                seen.add(factor)
                names.append(factor)
                evidence.append(dict(type='tracker_upgrade', upgrade_id=upgrade,
                                     mutator=factor, owner=player, loop=loop, count=count))
            continue
        if event_name not in ('NNet.Replay.Tracker.SUnitBornEvent',
                              'NNet.Replay.Tracker.SUnitInitEvent'):
            continue
        unit = event.get('m_unitTypeName')
        if isinstance(unit, bytes):
            unit = unit.decode('utf-8', errors='replace')
        factor = UNIT_FACTORS.get(unit)
        if factor is None or factor in seen:
            continue
        seen.add(factor)
        names.append(factor)
        evidence.append({'type': 'tracker_unit', 'unit_id': unit,
                         'mutator': factor, 'event': event_name,
                         'loop': event.get('_gameloop'),
                         'owner': event.get('m_controlPlayerId'),
                         'unit_tag_index': event.get('m_unitTagIndex'),
                         'unit_tag_recycle': event.get('m_unitTagRecycle')})
    if darkness == non_humans:
        names.append('Darkness')
        evidence.append(dict(type='tracker_upgrade_group', mutator='Darkness',
                             upgrades=['NoSnapshots'], owners=sorted(darkness), loop=0, count=1))
    return names, evidence


def _select_protocol(versions, header, protocol_build):
    if protocol_build is not None:
        if isinstance(protocol_build, bool):
            raise ValueError('Invalid protocol build')
        build = int(protocol_build)
        if build <= 0:
            raise ValueError('Invalid protocol build')
        return versions.build(build), build
    base = int(header['m_version']['m_baseBuild'])
    available = []
    for filename in versions.list_all():
        match = re.fullmatch(r'protocol(\d+)\.py', filename)
        if match and int(match.group(1)) <= base:
            available.append(int(match.group(1)))
    if not available:
        raise ValueError('No compatible installed replay protocol')
    build = max(available)
    return versions.build(build), build


def read_replay_factors(file, protocol_build=None, previous_result=None):
    """Read one replay without executing game code or importing Qt/application.

    A failed tracker with a valid settlement identity yields tracker_error.
    Callers may resolve it with a verified score and must otherwise treat it
    as unreadable. Other archive failures raise. Dependencies load lazily.
    """
    import mpyq
    from s2protocol import versions

    with open(file, 'rb') as stream:
        archive = mpyq.MPQArchive(stream)
        header = versions.latest().decode_replay_header(
            archive.header['user_data_header']['content'])
        protocol, selected_build = _select_protocol(versions, header, protocol_build)
        raw = archive.read_file('replay.initData')
        if not raw:
            raise ValueError('Replay initData is missing or empty')
        init = protocol.decode_replay_initdata(raw)
        names, indexes, evidence, warnings = _retry_factors(init)
        result = {'mutators': names, 'complete': bool(names),
                  'source': 'retry_indexes' if names else 'unknown',
                  'retry_indexes': indexes, 'evidence': evidence,
                  'protocol_build': selected_build, 'warnings': warnings}
        if names:
            result['seed_status'] = 'retry_indexes'
            return result
        from .seed_factors import INSTANCE_NAMES, MUTATORS, read_first_game
        assert len(MUTATORS) == len(INSTANCE_NAMES) == len(RETRY_NAMES) == 69
        assert tuple(INSTANCE_NAMES[key] for key in MUTATORS) == RETRY_NAMES
        status, seed = read_first_game(header, init)
        result['seed_status'] = status
        if seed:
            names = [RETRY_NAMES[i - 1] for i in seed['instance_indexes']]
            result.update(mutators=names, complete=True, source='seed_reconstruction', seed_tier=seed['tier'])
            evidence.append(seed)
        elif previous_result is not None and previous_result.get('source') != 'seed_reconstruction':
            # The index has already bound this v3 evidence to the same file SHA.
            return dict(previous_result, seed_status=status)
        else:
            from .summary_factors import replay_identity
            try:
                details_raw = archive.read_file('replay.details')
                if details_raw:
                    identity = replay_identity(header, protocol.decode_replay_details(details_raw), init)
                    if identity is not None:
                        result['summary_identity'] = identity
            except Exception:
                warnings.append('summary_identity_unreadable')
        try:
            raw = archive.read_file('replay.tracker.events')
            if not raw:
                raise ValueError('Replay tracker events are missing or empty')
            names, tracker_evidence = _tracker_factors(protocol.decode_replay_tracker_events(raw))
        except Exception:
            if seed:
                warnings.append('tracker_unreadable')
                return result
            if 'summary_identity' not in result:
                raise
            result['source'] = 'tracker_error'
            warnings.append('tracker_unreadable')
            return result
        result['evidence'].extend(tracker_evidence)
        if seed:
            extra = sorted(set(names) - set(result['mutators']))
            if extra:
                result['complete'] = False
                warnings.append('seed_tracker_conflict')
                evidence.append(dict(type='seed_tracker_conflict', tracker_only=extra))
                logging.getLogger(__name__).warning(
                    'seed_tracker_conflict %s: %s', Path(file).name, ', '.join(extra))
            return result
        if names:
            result.update(mutators=names, source='tracker_events')
        proof = _pool_proof(init)
        if proof:
            result['pool_proof'] = proof
        return result
