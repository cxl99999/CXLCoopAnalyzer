"""Replay seed reconstruction for content-audited Blizzard cooperative missions.

种子复算算法由 bbx 提供，2026-12-08，原文件 sha256
4f81850ee7941f5af303feb45806eb3594ac7b2ec4e0b7f63133f4d238560bba
Source: replay_mutators_minimal.py. The gameplay tables and RNG are from the original.
SCO supplies a decoded lobby and checks the published content attestations.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from collections import Counter
from functools import lru_cache

# Copyright (c) 2015-2017 Blizzard Entertainment
#
# Permission is hereby granted, free of charge, to any person obtaining a copy
# of this software and associated documentation files (the "Software"), to deal
# in the Software without restriction, including without limitation the rights
# to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
# copies of the Software, and to permit persons to whom the Software is
# furnished to do so, subject to the following conditions:
#
# The above copyright notice and this permission notice shall be included in
# all copies or substantial portions of the Software.
#
# THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
# IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
# FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
# AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
# LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
# OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN
# THE SOFTWARE.


CANDIDATES = (  # Instance ID, points, enabled Mutators instance. Order matters.
    ('ConcussiveAttacks', 1, 'ConcussiveAttacks'),
    ('EminentDomain', 1, 'StructureSteal'),
    ('EvasiveManeuvers', 1, 'SideStep'),
    ('LifeLeech', 1, 'LifeLeech'),
    ('OrbitalStrike', 1, 'OrbitalStrike'),
    ('PhotonOverload', 1, 'PhotonOverload'),
    ('Shortsighted', 1, 'ReducedVision'),
    ('TemporalField', 1, 'TemporalField'),
    ('TimeWarp', 1, 'TimeWarp'),
    ('AlienIncubation', 2, 'SpawnBroodlings'),
    ('Barrier', 2, 'Barrier'),
    ('Darkness', 2, 'BlackFog'),
    ('HardenedWill', 2, 'HardenedWill'),
    ('Inspiration', 2, 'Inspiration'),
    ('LaserDrill', 2, 'LaserDrill'),
    ('LongRange', 2, 'LongRange'),
    ('MineralShields', 2, 'Entomb'),
    ('MomentOfSilence', 2, 'MomentOfSilence'),
    ('PurifierBeam', 2, 'PurifierBeam'),
    ('ScorchedEarth', 2, 'FireFight'),
    ('SpeedFreaks', 2, 'UnitSpeed'),
    ('Twister', 2, 'Tornadoes'),
    ('WalkingInfested', 2, 'WalkingInfested'),
    ('AggressiveDeployment', 3, 'DropPods'),
    ('Diffusion', 3, 'DamageBounce'),
    ('DoubleEdged', 3, 'DamageReflect'),
    ('FatalAttraction', 3, 'DeathPull'),
    ('Fear', 3, 'Fear'),
    ('GoingNuclear', 3, 'Nukes'),
    ('LavaBurst', 3, 'LavaBurst'),
    ('MissileCommand', 3, 'MissileBarrage'),
    ('Outbreak', 3, 'InfestedTerranSpawner'),
    ('SelfDestruction', 3, 'DeathAOE'),
    ('WeMoveUnseen', 3, 'AllEnemiesCloaked'),
    ('Magnificent', 4, 'Magnificent'),
    ('Blizzard', 4, 'Blizzard'),
    ('Avenger', 5, 'Avenger'),
    ('MicroTransactions', 5, 'OrderCosts'),
    ('MutuallyAssuredDestruction', 5, 'HybridNuke'),
    ('PowerOverwhelming', 5, 'OopsAllCasters'),
    ('SlimPickings', 5, 'NoResources'),
    ('VoidReanimators', 5, 'Reanimators'),
    ('KillBots', 6, 'KillBots'),
    ('Minesweeper', 6, 'SpiderMines'),
    ('BlackDeath', 7, 'Plague'),
    ('JustDie', 7, 'JustDie'),
    ('Polarity', 7, 'Polarity'),
    ('Transmutation', 7, 'Evolve'),
    ('Propagators', 8, 'Propagate'),
    ('HeroesFromTheStorm', 10, 'HeroesFromTheStorm'),
    ('VoidRifts', 10, 'VoidRifts'),
    ('BoomBots', 10, 'BoomBots'),
)
MUTATORS = ('Random', 'WalkingInfested', 'InfestedTerranSpawner', 'BlackFog', 'TimeWarp', 'UnitSpeed', 'Magnificent', 'Entomb', 'Barrier', 'Avenger', 'SideStep', 'FireFight', 'LavaBurst', 'DeathAOE', 'DropPods', 'SpawnBroodlings', 'LaserDrill', 'LongRange', 'ReducedVision', 'HybridNuke', 'AllEnemiesCloaked', 'LazyWorkers', 'NoResources', 'ConcussiveAttacks', 'StoneZealots', 'JustDie', 'TemporalField', 'VoidRifts', 'Tornadoes', 'OrbitalStrike', 'PurifierBeam', 'Blizzard', 'Fear', 'PhotonOverload', 'SpiderMines', 'CycleRandom', 'Reanimators', 'Nukes', 'LifeLeech', 'OopsAllCasters', 'OrderCosts', 'MissileBarrage', 'Vertigo', 'UndyingEvil', 'Polarity', 'Evolve', 'UberDarkness', 'TrickOrTreat', 'FoodHunt', 'SharedSupply', 'DamageBounce', 'Plague', 'StructureSteal', 'GiftFight', 'KillKarma', 'AfraidOfTheDark', 'Insubordination', 'HeroesFromTheStorm', 'Inspiration', 'HardenedWill', 'Fireworks', 'RedEnvelopes', 'Sluggish', 'DamageReflect', 'DeathPull', 'Propagate', 'MomentOfSilence', 'KillBots', 'BoomBots')
LEVELS = ((2, 3, 4, 6), (2, 3, 7, 8), (2, 3, 9, 10), (2, 3, 11, 12), (2, 4, 15, 16), (2, 4, 19, 20))
MASK = 0xFFFFFFFF
SCALE = 4096
TABLE = (
    0x9927148E, 0x08C7AAFD, 0x1F3EE6D5, 0xDA55BBF6, 0x6A4AA075,
    0xFF97BDE8, 0x9FBC9BDE, 0x46A18A81, 0x63E30B6E, 0x5D6C7A76,
    0xCA69D388, 0x25B947C3, 0x3FA2AB83, 0xBA7C41A6, 0x0195ACE5,
    0xC109CF7E, 0x717062D9, 0x0205DB8D, 0x54EF8724, 0x3037D4C6,
    0x7BCB1BD0, 0xECD8E4B8, 0xDCADCE49, 0xC494A913, 0x0DAE398F,
    0x0EDD5218, 0x85F5FA78, 0x6DAFD258, 0x3B53B2A4, 0xBE50A551,
    0x11F42DFC, 0xF1169848, 0x663DDF86, 0x2F2E445E, 0x176B0736,
    0xB64C298B, 0xE75F89E2, 0xE121A7CD, 0xED65C94D, 0x239CEEFE,
    0x04B77D33, 0x402A9A9E, 0xF35B10B3, 0x921C7782, 0x571E4E20,
    0x8C067222, 0xFB732C67, 0xBF0AC259, 0x0CF95C79, 0x68121A28,
    0x42193474, 0xF884C0B1, 0x9D15F038, 0x6F3AF260, 0x91EB90B4,
    0x61357F1D, 0x5603325A, 0x932BC5A3, 0x434B0F80, 0x3CE0A8F7,
    0x2664D196,
)


def u32(x: int) -> int:
    return x & MASK


def i32(x: int) -> int:
    x &= MASK
    return x - (1 << 32) if x & 0x80000000 else x


def rol32(x: int, n: int) -> int:
    return ((x << n) | (x >> (32 - n))) & MASK


class RngState:
    def __init__(self, value: int, packed: int):
        self.value = value
        self.packed = packed
        self.draws = 0
        self.__post_init__()

    def __post_init__(self) -> None:
        self.value = u32(self.value)
        self.packed = u32(self.packed)
        # Seed-reachable states contain four aligned byte offsets into TABLE.
        for shift, period in ((24, 47), (16, 53), (8, 59), (0, 61)):
            offset = (self.packed >> shift) & 255
            if offset % 4 or offset >= period * 4:
                raise ValueError('packed state is not a valid seeded RNG state')

    @classmethod
    def seeded(cls, seed: int) -> RngState:
        seed = u32(seed)
        packed = ((seed % 47) << 26) | ((seed % 53) << 18)
        packed |= ((seed % 59) << 10) | ((seed % 61) << 2)
        return cls(seed, packed)

    def next_u32(self) -> int:
        self.draws += 1
        p = self.packed
        a, b, c, d = (p >> 24) & 255, (p >> 16) & 255, (p >> 8) & 255, p & 255
        a = a - 4 if a >= 4 else a + 184
        b = b - 12 if b >= 12 else b + 200
        c = c - 24 if c >= 24 else c + 212
        d = d - 28 if d >= 28 else d + 216
        delta = rol32(TABLE[a // 4], 1) ^ rol32(TABLE[b // 4], 2)
        delta ^= rol32(TABLE[c // 4], 3) ^ TABLE[d // 4]
        self.packed = (a << 24) | (b << 16) | (c << 8) | d
        self.value = u32(self.value + delta)
        return self.value

    def int_half_open(self, low: int, high_exclusive: int) -> int:
        """Native helper 0x140188650, including modulo-2**32 edge behavior."""
        random = self.next_u32()  # Always consumes once, even for width 0 or 1.
        width = u32(high_exclusive - low)
        return i32(u32(low) + ((width * random) >> 32))

    def random_int(self, low: int, high: int) -> int:
        """Galaxy RandomInt, inclusive upper bound for ordinary low <= high."""
        return self.int_half_open(low, u32(high + 1))

    def random_fixed_raw(self, low_raw: int, high_raw: int) -> int:
        """Galaxy RandomFixed; input/output are signed 32-bit fixed raw words."""
        random12 = self.next_u32() & 0xFFF
        delta = i32(high_raw - low_raw)  # Native SUB is 32 bit before MOVSXD.
        # Python >> equals native SAR, including negative nonintegral products.
        return i32(u32(low_raw) + ((delta * random12) >> 12))

    def advance(self, count: int) -> None:
        if count < 0:
            raise ValueError('draw count must be nonnegative')
        for _ in range(count):
            self.next_u32()

    def snapshot(self) -> dict[str, str]:
        return {'value': f'0x{self.value:08x}', 'packed': f'0x{self.packed:08x}'}



def signed_div(a, b):
    if b == 0:
        raise ValueError('division by zero')
    return (abs(a) // abs(b)) * (-1 if (a < 0) != (b < 0) else 1)


def int_to_fixed(a):
    # Native IntToFixed saturates! In this data profile no value reaches a limit.
    return max(-0x80000000, min(0x7fffffff, a * 4096))


def fixed_div(a_raw, b_raw):
    return i32(signed_div(a_raw * 4096, b_raw))


POINT_COUNTS = Counter(points for _, points, _ in CANDIDATES)


@lru_cache(maxsize=64)
def enumerate_templates(count, min_points, max_points):
    """Literal DFS order from Traverse/ConsiderMutationAbominationPointTemplate.

    Do NOT substitute a sorted list of combinations: reservoir draw order changes.
    Each template weight uses the same multiply/divide sequence as Galaxy int32.
    """
    if count not in (2, 3, 4):
        raise ValueError('unsupported mutator count')
    considered, found = [0] * 11, []

    def visit(point, points_total, mutator_total):
        for k in range(count + 1):
            considered[point] = k
            new_points = points_total + point * k
            new_count = mutator_total + k
            if new_count > count or new_points > max_points or k > POINT_COUNTS[point]:
                continue
            if k > 0 and new_count >= count and new_points >= min_points:
                weight = 1
                for p in range(1, point + 1):
                    for j in range(considered[p]):
                        weight = i32(weight * (POINT_COUNTS[p] - j))
                    for j in range(considered[p], 1, -1):
                        weight = signed_div(weight, j)
                template = tuple(considered[:point + 1] + [0] * (10 - point))
                found.append((template, weight))
            if point < 10:
                visit(point + 1, new_points, new_count)

    visit(1, 0, 0)
    return tuple(found)


@lru_cache(maxsize=6)
def count_weights(level):
    low, high, min_points, max_points = LEVELS[level - 1]
    # CT_SetMutationDifficultyLevel uses Plus1's 4..6 for ALL levels' baseline.
    baseline = {n: sum(w for _, w in enumerate_templates(n, 4, 6))
                for n in range(low, high + 1)}
    total_baseline = sum(baseline.values())
    result = []
    for n, base in baseline.items():
        target = fixed_div(int_to_fixed({2: 48, 3: 48, 4: 4}[n]), int_to_fixed(100))
        actual = fixed_div(int_to_fixed(base), int_to_fixed(total_baseline))
        modifier = fixed_div(target, actual) if actual > 0 else 0
        possible = sum(w for _, w in enumerate_templates(n, min_points, max_points))
        # Exact here: integer count * fixed modifier; all conversions in range.
        assert 0 <= possible < 524288
        weight = i32((int_to_fixed(possible) * modifier) >> 12)
        result.append((n, weight))
    return min_points, max_points, tuple(result)


def choose_mutators(rng, level):
    min_points, max_points, weights = count_weights(level)
    trace = {'start_state': rng.snapshot(), 'start_draw': rng.draws, 'count_draws': []}
    total_weight = chosen_count = 0
    for n, weight in weights:
        total_weight = i32(total_weight + weight)
        draw = rng.random_fixed_raw(0, total_weight)
        if draw <= weight:
            chosen_count = n
        trace['count_draws'].append({'count': n, 'weight_raw': weight,
                                     'total_raw': total_weight, 'random_raw': draw})
    trace['chosen_count'] = chosen_count
    template, total_combos = None, 0
    candidates = enumerate_templates(chosen_count, min_points, max_points)
    for candidate, weight in candidates:
        total_combos = i32(total_combos + weight)
        if rng.random_int(1, total_combos) <= weight:
            template = candidate
    if template is None:
        raise ValueError('no point template selected')
    enabled, draws = [], []
    for point in range(1, 11):
        for _ in range(template[point]):
            seen, selected = 0, None
            for instance, points, mutator in CANDIDATES:
                if points != point or mutator in enabled:
                    continue
                seen += 1
                if rng.random_int(1, seen) == seen:
                    selected = mutator
            enabled.append(selected)
            draws.append(seen)
            # EnableDisableMutator stores the enabled flag here; initialization
            # triggers run later in CT_InitializeAll, not during this reservoir.
    trace.update(template=list(template[1:]), template_draws=len(candidates),
                 total_combinations=total_combos, reservoir_draws=draws,
                 end_draw=rng.draws, end_state=rng.snapshot())
    return enabled, trace


def derive_bank_seed(seed, slots):
    upstream = RngState.seeded(seed)
    race_slots = [i for i, slot in enumerate(slots)
                  if slot['m_control'] > 1 and slot['m_racePref']['m_race'] is None]
    # ResolveLobbyRaces consumes exactly one draw per such slot, even if its
    # allowed-race population has size zero or one. No guessed constant offset.
    upstream.advance(len(race_slots))
    return upstream.next_u32(), race_slots


# Complete ordered dependency fingerprints of bbx’s three verified 98370 profiles.
VALIDATED_98370_CHAINS = frozenset((
    '98f0b773017d14928188bdf06572368fdced69a022fc955644e222aafd9625fd',
    '1c5e14a49db3a1cb90ce9c56c6518216a9129307d225f20354dcb540397c0d98',
    'f10f81d394f91e2ced021cd0bd627d93d3545de62a8755c496c993065774d330',
))


@lru_cache(maxsize=1)
def audit_tables():
    """Load static SHA-256 attestations. Never open the Battle.net cache."""
    with Path(__file__).with_name('seed_audit.json').open(encoding='utf-8') as stream:
        return json.load(stream)


def content_profile(base_build, data_build, handles):
    if type(base_build) is not int or base_build < 92028:
        return 'unsupported_rng_build', None
    if not isinstance(handles, (tuple, list)) or not handles or any(
            not isinstance(h, bytes) or len(h) != 40 or h[:4] != b's2ma' for h in handles):
        return 'invalid_dependency_handles', None
    audit = audit_tables()
    chain = [h[8:].hex() for h in handles]
    if len(chain) != len(set(chain)):
        return 'duplicate_dependency_handle', None
    star_indexes = [i for i, digest in enumerate(chain) if digest in audit['starcoop']]
    if len(star_indexes) != 1:
        return 'unverified_starcoop', None
    star = star_indexes[0]
    map_hash = chain[-1]
    mission = audit['maps'].get(map_hash)
    if star == len(chain) - 1 or not mission or not mission.get('approved'):
        return 'unaudited_map', None
    later = chain[star+1:-1]
    if any(not audit['dependencies'].get(h, {}).get('approved') for h in later):
        return 'unaudited_later_dependency', None
    if not set(mission['required_later_dependencies']).issubset(later):
        return 'missing_map_dependency', None
    # The allowlisted StarCoop archives have byte-identical allocation scripts
    # and catalog to 98370. A known-answer pair is keyed by build and mission.
    name = mission['name']
    if base_build == 98370:
        fingerprint = hashlib.sha256(b''.join(h[8:] for h in handles)).hexdigest()
        validated = data_build == 98370 and fingerprint in VALIDATED_98370_CHAINS
    else:
        validated = any(build == base_build and audit['maps'][archive]['name'] == name
                        for build, archive in audit['validated'])
    return 'seed_reconstruction', dict(
        tier='validated' if validated else 'extended', profile=name,
        starcoop_sha256=chain[star], map_sha256=map_hash,
        map_script_sha256=mission['script_sha256'])


# Mutators UserData instance IDs bound to the SCO catalog display labels.
# Keep this independent of the positional lookup in replay_factors.RETRY_NAMES.
INSTANCE_NAMES = {
    'AfraidOfTheDark': 'Extreme Caution',
    'AllEnemiesCloaked': 'We Move Unseen',
    'Avenger': 'Avenger',
    'Barrier': 'Barrier',
    'BlackFog': 'Darkness',
    'Blizzard': 'Blizzard',
    'BoomBots': 'Boom Bots',
    'ConcussiveAttacks': 'Concussive Attacks',
    'CycleRandom': 'Chaos Studios',
    'DamageBounce': 'Diffusion',
    'DamageReflect': 'Double-Edged',
    'DeathAOE': 'Self Destruction',
    'DeathPull': 'Fatal Attraction',
    'DropPods': 'Aggressive Deployment',
    'Entomb': 'Mineral Shields',
    'Evolve': 'Transmutation',
    'Fear': 'Fear',
    'FireFight': 'Scorched Earth',
    'Fireworks': 'Fireworks',
    'FoodHunt': 'Turkey Shoot',
    'GiftFight': 'Gift Exchange',
    'HardenedWill': 'Hardened Will',
    'HeroesFromTheStorm': 'Heroes from the Storm',
    'HybridNuke': 'Mutually Assured Destruction',
    'InfestedTerranSpawner': 'Outbreak',
    'Inspiration': 'Inspiration',
    'Insubordination': 'Insubordination',
    'JustDie': 'Just Die!',
    'KillBots': 'Kill Bots',
    'KillKarma': 'Naughty List',
    'LaserDrill': 'Laser Drill',
    'LavaBurst': 'Lava Burst',
    'LazyWorkers': 'Nap Time',
    'LifeLeech': 'Life Leech',
    'LongRange': 'Long Range',
    'Magnificent': 'Mag-nificent',
    'MissileBarrage': 'Missile Command',
    'MomentOfSilence': 'Moment Of Silence',
    'NoResources': 'Slim Pickings',
    'Nukes': 'Going Nuclear',
    'OopsAllCasters': 'Power Overwhelming',
    'OrbitalStrike': 'Orbital Strike',
    'OrderCosts': 'Micro Transactions',
    'PhotonOverload': 'Photon Overload',
    'Plague': 'Black Death',
    'Polarity': 'Polarity',
    'Propagate': 'Propagators',
    'PurifierBeam': 'Purifier Beam',
    'Random': 'Random',
    'Reanimators': 'Void Reanimators',
    'RedEnvelopes': 'Lucky Envelopes',
    'ReducedVision': 'Shortsighted',
    'SharedSupply': 'Sharing Is Caring',
    'SideStep': 'Evasive Maneuvers',
    'Sluggish': 'Sluggishness',
    'SpawnBroodlings': 'Alien Incubation',
    'SpiderMines': 'Minesweeper',
    'StoneZealots': 'Stone Zealots',
    'StructureSteal': 'Eminent Domain',
    'TemporalField': 'Temporal Field',
    'TimeWarp': 'Time Warp',
    'Tornadoes': 'Twister',
    'TrickOrTreat': 'Trick or Treat',
    'UberDarkness': 'Afraid of the Dark',
    'UndyingEvil': 'Undying Evil',
    'UnitSpeed': 'Speed Freaks',
    'Vertigo': 'Vertigo',
    'VoidRifts': 'Void Rifts',
    'WalkingInfested': 'Walking Infested',
}


def read_first_game(header, init):
    """Return a gate status and optional evidence for a verified first game."""
    try:
        version = dict(base_build=header['m_version']['m_baseBuild'], data_build=header['m_dataBuildNum'])
        lobby = init['m_syncLobbyState']
        slots = lobby['m_lobbyState']['m_slots']
        if len(slots) < 2:
            return 'unsupported_player_layout', None
        if not any(slot['m_brutalPlusDifficulty'] for slot in slots[:2]):
            return 'not_brutal_plus', None
        description = lobby['m_gameDescription']
        if description['m_isBlizzardMap'] is not True:
            return 'not_blizzard_map', None
        if description['m_hasExtensionMod'] is not False or description['m_hasNonBlizzardExtensionMod'] is not False:
            return 'extension_mod', None
        options = description['m_gameOptions']
        if (options['m_battleNet'] is not True
                or not lobby['m_userInitialData'] or any(
                    user['m_testMap'] is not False or user['m_testAuto'] is not False
                    for user in lobby['m_userInitialData'])):
            return 'unsupported_development_startup', None
        players = slots[:2]
        if (any(s['m_control'] != 2 or s['m_observe'] != 0 or not s['m_commander'] for s in players)
                or any(s['m_control'] == 2 for s in slots[2:])
                or players[0]['m_brutalPlusDifficulty'] != players[1]['m_brutalPlusDifficulty']):
            return 'unsupported_player_layout', None
        level = players[0]['m_brutalPlusDifficulty']
        if type(level) is not int or not 1 <= level <= 6:
            return 'unsupported_brutal_plus', None
        # Replays with absent, partial, or conflicting retry data must never
        # enter the reference calculator's first-game branch.
        for slot in slots:
            retry = slot['m_retryMutationIndexes']
            if not isinstance(retry, (list, tuple)) or len(retry) != 4:
                return 'invalid_retry_indexes', None
            if any(type(i) is not int or i != 0 for i in retry):
                return 'nonzero_retry_indexes', None
        status, profile = content_profile(version['base_build'], version['data_build'], description['m_cacheHandles'])
        if profile is None:
            return status, None
        seed = lobby['m_lobbyState']['m_randomSeed']
        bank_seed, race_slots = derive_bank_seed(seed, slots)
        rng = RngState.seeded(bank_seed)
        # libCOMI_InitVariables consumes these two draws before mutator allocation.
        nova_position = rng.random_int(1, 143)
        nova_step = rng.random_int(1, 7)
        ids, trace = choose_mutators(rng, level)
    except (KeyError, IndexError, TypeError, ValueError, OSError):
        return 'invalid_seed_input', None
    return 'seed_reconstruction', dict(
        type='seed_reconstruction', **profile, base_build=version['base_build'],
        data_build=version['data_build'], level=level,
        lobby_seed=seed, bank_seed=bank_seed, random_race_slots=race_slots,
        upstream_draws=len(race_slots) + 1, nova_position=nova_position, nova_step=nova_step,
        instance_indexes=[MUTATORS.index(m) + 1 for m in ids], instance_ids=ids,
        template=trace['template'], count_draws=len(trace['count_draws']),
        template_draws=trace['template_draws'], reservoir_draws=trace['reservoir_draws'],
        total_draws=trace['end_draw'])
