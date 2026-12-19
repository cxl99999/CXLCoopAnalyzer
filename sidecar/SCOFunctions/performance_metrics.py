"""Co-op activity and economy landmarks, on the replay's game clock."""

PERFORMANCE_VERSION = 1
LOOPS_PER_SECOND = 16
REPEAT_COMMAND_LOOPS = 7  # ~0.42 s in Sc2gears; nearest game tick
SWITCH_SELECTION_LOOPS = 4
AFK_START = 60
AFK_GAP = 60
WORKER_TIME = 360
STATS_INTERVAL = 10

# Only construction (SUnitInitEvent), never a starting unit, morph, lift or landing.
TOWN_HALLS = frozenset({
    'CommandCenter', 'OrbitalCommand', 'PlanetaryFortress', 'CommandCenterMengsk',
    'SICommandCenter', 'HHCommandCenter', 'TychusCommandCenter',
    'Nexus', 'Hatchery', 'Lair', 'Hive', 'HatcheryStetmann', 'LairStetmann', 'HiveStetmann',
    'DehakaHatchery', 'DehakaAirTownHall', 'PrimalTownHall',
})

COMMAND = 'NNet.Game.SCmdEvent'
SELECTION = 'NNet.Game.SSelectionDeltaEvent'
GROUP = 'NNet.Game.SControlGroupUpdateEvent'
TARGET_UPDATES = {'NNet.Game.SCmdUpdateTargetPointEvent', 'NNet.Game.SCmdUpdateTargetUnitEvent'}
ACTIVITY_ONLY = {'NNet.Game.SUnitClickEvent', 'NNet.Game.STriggerPingEvent', 'NNet.Game.STriggerButtonPressedEvent'}
ACTIONS = {*ACTIVITY_ONLY, COMMAND, SELECTION, GROUP, *TARGET_UPDATES}
RECALL_GROUP = 2
ACTIVE_SELECTION = 10
QUEUE_FLAG = 2


class Performance:
    def __init__(self, start_time):
        self.start = start_time
        self.workers6 = self.expansion = None
        self.actions = self.effective = 0
        self.last_loop = self.last_key = self.command_key = None
        self.double_tap = False
        self.activity = []

    def action(self, event):
        """Count physical inputs for idle gaps, then discount redundant actions for eAPM."""
        kind = event['_event']
        loop = event['_gameloop']
        if kind == SELECTION and event.get('m_controlGroupId', ACTIVE_SELECTION) != ACTIVE_SELECTION:
            return  # passive changes to a stored group
        self.activity.append(loop / LOOPS_PER_SECOND)
        if kind in ACTIVITY_ONLY:
            return
        gap = loop - self.last_loop if self.last_loop is not None else float('inf')
        redundant = double_tap = False

        if kind == COMMAND or kind in TARGET_UPDATES:
            # A repeated order can be encoded as only a target update. Keep queued
            # waypoints, and do not compare commands across a selection change.
            if kind == COMMAND:
                ability = event.get('m_abil') or {}
                self.command_key = ('cmd', ability.get('m_abilLink'), ability.get('m_abilCmdIndex'),
                                    bool(event.get('m_cmdFlags', 0) & QUEUE_FLAG))
            key = self.command_key or ('target', None, None, False)
            redundant = not key[-1] and key == self.last_key and gap <= REPEAT_COMMAND_LOOPS
        elif kind == GROUP and event.get('m_controlGroupUpdate') != RECALL_GROUP:
            key = ('assign', event.get('m_controlGroupIndex'), event.get('m_controlGroupUpdate'))
            redundant = key == self.last_key
        else:
            key = ('select', event.get('m_controlGroupIndex') if kind == GROUP else None)
            if self.last_key and self.last_key[0] == 'select' and gap <= SWITCH_SELECTION_LOOPS:
                # A second recall can center the camera. Further taps in a burst are noise.
                double_tap = kind == GROUP and key == self.last_key
                redundant = not double_tap or self.double_tap

        self.last_loop, self.last_key, self.double_tap = loop, key, double_tap
        self.actions += 1
        self.effective += int(not redundant)

    def stats(self, time, stats):
        # Sample at or just before 6:00. Never carry a stale point across a leave.
        if WORKER_TIME - STATS_INTERVAL < time - self.start <= WORKER_TIME:
            self.workers6 = stats.get('m_scoreValueWorkersActiveCount')

    def build(self, time, unit):
        if self.expansion is None and time > self.start and unit in TOWN_HALLS:
            self.expansion = time - self.start

    def result(self, apm, end, message_times):
        # Scale the existing (duration-adjusted, rounded) APM. The client and
        # replay event stream don't count identical actions, especially on leave.
        eapm = round(apm * self.effective / self.actions, 1) if self.actions else 0
        self.activity.extend(message_times)
        last = self.start + AFK_START
        count = longest = 0
        for time in sorted(self.activity) + [end]:
            if time < last or time > end:
                continue
            gap = time - last
            if gap >= AFK_GAP:
                count += 1
                longest = max(longest, gap)
            last = time

        return dict(version=PERFORMANCE_VERSION, eapm=eapm,
                    redundancy=(apm - eapm) / apm if apm else 0,
                    afk_count=count, afk_longest=longest,
                    workers6=self.workers6 if end - self.start >= WORKER_TIME else None,
                    expansion=self.expansion)
