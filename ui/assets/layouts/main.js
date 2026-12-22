var masteryNames = {
    'Abathur': ['Toxic Nest Damage', 'Mend Healing Duration', 'Symbiote Ability Improvement', 'Double Biomass Chance', 'Toxic Nest Maximum Charges and Cooldown', 'Structure Morph and Evolution Rate'],
    'Alarak': ['Alarak Attack Damage', 'Combat Unit Attack Speed', 'Empower Me Duration', 'Death Fleet Cooldown', 'Structure Overcharge Shield and Attack Speed', 'Chrono Boost Efficiency'],
    'Artanis': ['Shield Overcharge Duration and Damage Absorption', 'Guardian Shell Life and Shield Restoration', 'Energy Regeneration and Cooldown Reduction', 'Speed Increases for Warped In Units', 'Chrono Boost Efficiency', 'Initial and Maximum Spear of Adun Energy'],
    'Dehaka': ['Devour Healing Increase', 'Devour Buff Duration', 'Greater Primal Wurm Cooldown', 'Pack Leaders Active Duration', 'Gene Mutation Chance', 'Dehaka Attack Speed'],
    'Fenix': ['Fenix Suit Attack Speed', 'Fenix Suit Offline Energy Regeneration', 'Champion A.I. Attack Speed', 'Champion A.I. Life and Shields', 'Chrono Boost Efficiency', 'Extra Starting Supply'],
    'Horner': ['Strike Fighter Area of Effect', 'Stronger Death Chance', 'Significant Other Bonuses', 'Double Salvage Chance', 'Air Fleet Travel Distance', 'Mag Mine Charges, Cooldown, and Arming Time'],
    'Karax': ['Combat Unit Life and Shield', 'Structure Life and Shields', 'Repair Beam Healing Rate', 'Chrono Wave Energy Generation', 'Chrono Boost Efficiency', 'Initial and Maximum Spear of Adun Energy'],
    'Kerrigan': ['Kerrigan Energy Regeneration', 'Kerrigan Attack Damage', 'Combat Unit Vespene Gas Cost', 'Augmented Immobilization Wave', 'Expeditious Evolutions', 'Primary Ability Damage and Attack Speed'],
    'Nova': ['Nuke and Holo Decoy Cooldown', 'Griffin Airstrike Cost', 'Nova Primary Ability Improvement', 'Combat Unit Attack Speed', 'Nova Energy Regeneration', 'Unit Life Regeneration'],
    'Raynor': ['Research Resource Cost', 'Speed Increases for Drop Pod Units', 'Hyperion Cooldown', 'Banshee Airstrike Cooldown', 'Medics Heal Additional Target', 'Mech Attack Speed'],
    'Stetmann': ['Upgrade Resource Cost', 'Gary Ability Cooldown', 'Stetzone Bonuses', 'Maximum Egonergy Pool', 'Deploy Stetellite Cooldown', 'Structure Morph Rate'],
    'Stukov': ['Volatile Infested Spawn Chance', 'Infest Structure Cooldown', 'Aleksander Cooldown', 'Apocalisk Cooldown', 'Infested Infantry Duration', 'Mech Attack Speed'],
    'Swann': ['Concentrated Beam Width and Damage', 'Combat Drop Duration and Life', 'Immortality Protocol Cost and Build Time', 'Structure Health', 'Vespene Drone Cost', 'Laser Drill Build Time, Upgrade Time, and Upgrade Cost'],
    'Tychus': ['Tychus Attack Speed', 'Tychus Shredder Grenade Cooldown', 'Tri-Outlaw Research Improvement', 'Outlaw Availability', 'Medivac Pickup Cooldown', 'Odin Cooldown'],
    'Vorazun': ['Dark Pylon Range', 'Black Hole Duration', 'Shadow Guard Duration', 'Time Stop Unit Speed Increase', 'Chrono Boost Efficiency', 'Initial and Maximum Spear of Adun Energy'],
    'Zagara': ['Zagara And Queen Regen', 'Zagara Attack Damage', 'Intensified Frenzy', 'Zergling Evasion', 'Roach Damage and Life', 'Baneling Attack Damage'],
    'Zeratul': ['Zeratul Attack Speed', 'Combat Unit Attack Speed', 'Artifact Fragment Spawn Rate', 'Support Calldown Cooldown Reduction', 'Legendary Legion Cost', 'Avatar Cooldown'],
    'Mengsk': ['Laborer and Trooper Imperial Support', 'Royal Guard Support', 'Terrible Damage', 'Royal Guard Cost  ', 'Starting Imperial Mandate', 'Royal Guard Experience Gain Rate']
};

bonus_numbers = {
    'Chain of Ascension': 2,
    'Cradle of Death': 2,
    'Dead of Night': 1,
    'Lock & Load': 1,
    'Malwarfare': 2,
    'Miner Evacuation': 2,
    'Mist Opportunities': 2,
    'Oblivion Express': 2,
    'Part and Parcel': 2,
    'Rifts to Korhal': 2,
    'Scythe of Amon': 3,
    'Temple of the Past': 3,
    'The Vermillion Problem': 1,
    'Void Launch': 3,
    'Void Thrashing': 1
};

var showmutators = false;
var function_is_running = false;
var PORT = 18338;
var DURATION = 60;
var maxUnits = 5;
var gP1Color = '#00BB00';
var gP2Color = '#FFFF00';
var gP3Color = '#ff4b3e';
var toBeShown = false;
var winrateTime = 12;
var showingWinrateStats = false;
var last_shown_file = '';
const manualReplayPage = new URLSearchParams(location.search).get('surface') === 'manual';
var do_not_use_websocket = manualReplayPage || !!window.scoNativeGameView;
if (manualReplayPage) document.documentElement.classList.add('manual-desktop');
// Leave browser/OBS and the independently rendered inspector on their own layouts.
const gameSurface = window.scoNativeGameView && !manualReplayPage ? createGameSurface() : null;
let gamePhaseTimer = null;
let gameTransitionEnd = null;
let gameFramePending = false;
let gameMotionEnabled = false;
let gameAutoDuration = null;
let gameReceivedHidden = false;
let gameHiddenDeadline = null;

function createGameSurface() {
    const surface = document.createElement('div');
    surface.id = 'game-replay-surface';
    document.body.prepend(surface);
    ['bgdiv', 'analysis-panel', 'stats'].forEach(id => surface.appendChild(document.getElementById(id)));
    document.body.dataset.gameReplayPhase = 'hidden';
    return surface;
}

function gamePhase(phase) {
    clearTimeout(gamePhaseTimer);
    if (gameTransitionEnd) {
        gameSurface.removeEventListener('transitionend', gameTransitionEnd);
        gameTransitionEnd = null;
    }
    document.body.dataset.gameReplayPhase = phase;
}

function afterGameTransition(target, finish) {
    // A renderer may begin the CSS transition a frame or two after our JS
    // command. A nominal 165ms JS timeout can cut a real 165ms fade short.
    const finished = () => Number(getComputedStyle(gameSurface).opacity) === target;
    if (finished()) {
        finish();
        return;
    }
    gameTransitionEnd = event => {
        if (event.target === gameSurface && event.propertyName === 'opacity' && finished()) finish();
    };
    gameSurface.addEventListener('transitionend', gameTransitionEnd);
    // If a custom stylesheet removes the transition, still settle the logical state (must exceed 1000ms fade-in).
    gamePhaseTimer = setTimeout(finish, 1500);
}

function setGameReplayMotion(enabled) {
    gameMotionEnabled = enabled;
    if (!gameSurface || enabled || gameFramePending) return;
    const phase = document.body.dataset.gameReplayPhase;
    if (phase === 'entering') gamePhase('shown');
    if (phase === 'leaving') hidestats();
}

function prepareGameReplayFrame(enabled, hidden) {
    clearTimeout(replayHideTimer);
    gameAutoDuration = null;
    gameFramePending = true;
    gameMotionEnabled = enabled;
    gameReceivedHidden = hidden;
    gameHiddenDeadline = null;
    // Chromium renders the updated charts and card at full opacity under the
    // native mask before Qt checks its compositor marker.
    gamePhase('staging');
}

function enterGameReplay() {
    gamePhase(gameMotionEnabled ? 'entering' : 'shown');
    if (gameMotionEnabled) {
        afterGameTransition(1, () => gamePhase('shown'));
    }
}

function expireGameReplay() {
    if (!gameMotionEnabled) {
        hidestats();
        return;
    }
    gamePhase('leaving');
    afterGameTransition(0, hidestats);
}

function commitGameReplayFrame(serial) {
    if (!gameFramePending || serial !== stagedReplayFrame) return;
    gameFramePending = false;
    if (gameHiddenDeadline !== null) {
        // Preserve SCO's force-hide behaviour: releasing the switch hours later
        // cannot resurrect an expired settlement. A quick release shows its remainder.
        gameAutoDuration = gameHiddenDeadline - Date.now();
        gameHiddenDeadline = null;
        if (gameAutoDuration <= 0) hidestats();
    }
    if (!toBeShown) {
        gamePhase('hidden');
        return;
    }
    // If the mode changed after a non-animated frame had already been
    // committed under the native mask, keep that fully drawn frame visible.
    if (document.body.dataset.gameReplayPhase !== 'shown') enterGameReplay();
    if (gameAutoDuration !== null) {
        replayHideTimer = setTimeout(expireGameReplay, gameAutoDuration);
    }
}

function interruptGameReplay() {
    if (!gameSurface) return;
    hidestats();
}
var minimum_kills = 1; // minimum number of kills for a unit to be shown
var show_charts = {};
var show_player_total_kills = false;
var func_on_new_data = null;

// UI strings use English as the fallback. Map, unit, commander and mastery
// names are game data; the factor catalog supplies localized descriptions.
const overlayCopy = {
    en: {
        loading: 'Reading replay…',
        archiveSummary: 'Saved summary · Kill counts, unit details, charts and bonus objectives were not recorded.',
        indexedTime: '{0} indexed',
        empty: 'No replay selected', record: 'Best time', bonus: 'bonus {0}/{1}', apm: '{0} APM', epm: '{0} EPM',
        unit: 'Unit', share: 'Share', kills: 'Kills', made: 'Made', lost: 'Lost',
        weekly: 'Weekly ({0})', custom: 'Custom ({0})', brutalPlus: 'Brutal+{0}',
        victory: 'Victory', defeat: 'Defeat', session: 'Session · {0} wins / {1} games',
        random: 'Randomized commander · {0} ({1})', uploaded: 'Replay uploaded successfully',
        uploadFailed: 'Replay upload failed · {0}',
        ally: 'Ally {0}',
        relative: 'Relative level {0} / 5',
        confidence_low: 'Low confidence ({0})', confidence_medium: 'Medium confidence ({0})',
        confidence_high: 'High confidence ({0})',
        level1: 'Contributes much less than you', level2: 'Contributes a little less than you',
        level3: 'About the same as you', level4: 'Contributes more than you', level5: 'Contributes much more than you',
        noEstimate: 'No comparable data yet, no estimate',
        levelNote: 'AI-generated, for reference only. It compares past contributions with yours and is not a rating of the player.',
        effectiveApm: 'Effective APM {0}', typicalApm: ' · typical for commander {0}',
        pair: '{0} Ally {1} · You {2}',
        games: '{0} games', oneGame: '1 game', recordWL: '{0}W {1}L', frequent: 'Most played: {0}',
        lastGame: 'Last teamed up {0}', today: 'today', yesterday: 'yesterday', daysAgo: '{0} days ago',
        army8: 'Army at 8 min', killShare: 'Kill share', compared: '± vs. commander median · All allies for APM or small samples',
        redundant: 'Redundant', workers6: 'Workers at 6 min', expansion: 'Expansion', none: 'none',
        afk: 'AFK periods', longest: 'Longest', parsedGames: 'Details: {0}/{1} games',
        earlyExit: 'Ally left early in {0}', note: 'Note: {0}',
        shortLoss: 'Lost {0} within 5 minutes. No record of the ally leaving first.',
        army: 'Army value', supply: 'Supply used',
        killed: 'Kill count', mining: 'Resource collection rate', minerals: 'Minerals',
        vespene: 'Vespene', resources: 'Resources', chartAxes: '{0} · Horizontal axis: game time (min:sec); vertical axis: {0}',
        amon: 'Amon', terran: 'Terran', zerg: 'Zerg', protoss: 'Protoss', unknownAI: 'Unidentified AI',
        casual: 'Casual', normal: 'Normal', hard: 'Hard', brutal: 'Brutal', unknown: 'Unknown',
        invalidUpload: 'Not valid replay for upload', error: 'Error'
    },
    zh: {
        loading: '正在读取录像…',
        archiveSummary: '历史摘要 · 未保存击杀数、单位明细、图表和奖励目标。',
        indexedTime: '{0}（索引时长）',
        empty: '未选择录像', record: '最快纪录', bonus: '奖励目标 {0}/{1}', apm: '{0} APM', epm: '{0} EPM',
        unit: '单位', share: '占比', kills: '击杀', made: '生产', lost: '损失',
        weekly: '每周突变（{0}）', custom: '自定义突变（{0}）', brutalPlus: '残酷+{0}',
        victory: '胜利', defeat: '失败', session: '本次会话 · {0} 胜 / {1} 局',
        random: '随机指挥官 · {0}（{1}）', uploaded: '录像上传成功',
        uploadFailed: '录像上传失败 · {0}',
        ally: '队友 {0}',
        relative: '相对水平 {0} / 5',
        confidence_low: '置信度低（{0} 局）', confidence_medium: '置信度中（{0} 局）',
        confidence_high: '置信度高（{0} 局）',
        level1: '贡献明显低于你', level2: '贡献略低于你', level3: '与你相当',
        level4: '贡献高于你', level5: '贡献明显高于你',
        noEstimate: '暂无可比数据，无法估算相对水平',
        levelNote: 'AI 生成，仅供参考。只反映历史对局中与你的贡献对比，不代表玩家的绝对水平。',
        effectiveApm: '有效操作 EPM {0}', typicalApm: ' · 同指挥官常见 {0}',
        pair: '{0} 队友 {1} · 你 {2}',
        games: '合作 {0} 局', oneGame: '合作 1 局', recordWL: '{0} 胜 {1} 负', frequent: '常用：{0}',
        lastGame: '上次合作 {0}', today: '今天', yesterday: '昨天', daysAgo: '{0} 天前',
        army8: '8 分钟部队', killShare: '击杀占比', compared: '± 对比同指挥官中位数，APM 或样本不足时对比全体队友',
        redundant: '冗余', workers6: '6 分钟农民', expansion: '二矿', none: '无',
        afk: '挂机', longest: '最长', parsedGames: '详细数据 {0}/{1} 局',
        earlyExit: '中途退出 {0} 次', note: '备注：{0}',
        shortLoss: '其中 {0} 局在 5 分钟内失败，未记录到队友先退出',
        army: '部队价值', supply: '已用人口', killed: '击杀数',
        mining: '资源采集速率', minerals: '晶体矿', vespene: '高能瓦斯', resources: '资源',
        chartAxes: '{0} · 横轴为游戏时间（分：秒），纵轴为{0}',
        amon: '埃蒙', terran: '人类', zerg: '异虫', protoss: '星灵', unknownAI: '未识别的敌方阵容',
        casual: '休闲', normal: '普通', hard: '困难', brutal: '残酷', unknown: '未知',
        invalidUpload: '此录像不符合上传条件', error: '发生错误'
    }
};
let appReplay = null;
let lastPlayerStats = null;
let playerStatsTimer = null;
let showAllyLevel = true;
let allyCardDetails = false;
let lastUpload = null;
let loadingMap = '';
let replayHideTimer = null;
let messageTimer = null;
function text(id, value) {
    document.getElementById(id).textContent = value == null ? '' : value;
}
function formatCopy(key, ...values) {
    const lang = document.documentElement.lang;
    const localized = (overlayCopy[lang] || {})[key] || overlayCopy.en[key] || key;
    return localized.replace(/{(\d+)}/g, (_, n) => values[n]);
}
function resultText(result) {
    return /^(victory|defeat)$/i.test(result) ? formatCopy(result.toLowerCase()) : result;
}
// Translate structured fields only. A player or a unit can legally have the same name as a UI term.
function difficultyText(difficulty) {
    if (document.documentElement.lang !== 'zh') return difficulty;
    return difficulty.split('/').map(part => {
        const key = part.trim().toLowerCase();
        if (['casual', 'normal', 'hard', 'brutal', 'unknown'].includes(key)) return formatCopy(key);
        const plus = /^(?:brutal|b)\+\s*([1-6]?)$/i.exec(key);
        return plus ? formatCopy('brutalPlus', plus[1]) : part;
    }).join('/');
}
function enemyText(value) {
    if (!value) return value;
    const key = {'terran': 'terran', '人类': 'terran', 'zerg': 'zerg', '异虫': 'zerg',
                 'protoss': 'protoss', '星灵': 'protoss', 'unidentified ai': 'unknownAI',
                 '未识别的 ai': 'unknownAI'}[value.toLowerCase()];
    return key ? formatCopy(key) : scoDisplayName('terms', value);
}
let gameNames = {maps: {}, mutators: {}, aliases: {}, terms: {}};
let gameTermsLower = null;
function scoDisplayName(group, value) {
    if (document.documentElement.lang !== 'zh' || typeof value !== 'string' || !value) return value;
    const key = group === 'mutators' ? (gameNames.aliases[value] || value) : value.trim();
    const table = gameNames[group] || {};
    if (table[key]) return table[key];
    if (group === 'terms' && table) {
        if (!gameTermsLower || gameTermsLower._src !== table) {
            gameTermsLower = Object.create(null);
            gameTermsLower._src = table;
            for (const [k, v] of Object.entries(table)) gameTermsLower[k.trim().toLowerCase()] = v;
        }
        const ci = gameTermsLower[key.toLowerCase()];
        if (ci) return ci;
    }
    return value;
}
function setGameTerm(element, name) {
    element.dataset.gameTerm = name;
    element.textContent = scoDisplayName('terms', name);
}
function renderPlayerLabels(data) {
    ['main', 'ally'].forEach((prefix, index) => {
        const n = index + 1;
        fillCommander('com' + n, data[prefix + 'Commander'], data[prefix + 'CommanderLevel']);
        text('CMtalent' + n, scoDisplayName('terms', data[prefix + 'Prestige']));
        const apm = data[prefix + 'APM'];
        const epm = data[prefix + 'EPM'];
        text('apm' + n, [apm != null && formatCopy('apm', apm),
            Number.isFinite(epm) && formatCopy('epm', Math.round(epm))].filter(Boolean).join(' · '));
    });
}
function scoSetLanguage(value) {
    document.documentElement.lang = /^(zh|中文)/i.test(value || '') ? 'zh' : 'en';
    document.querySelectorAll('[data-copy]').forEach(el => { el.textContent = formatCopy(el.dataset.copy); });
    if (appReplay) {
        renderSummary(appReplay);
        renderPlayerLabels(appReplay);
        document.querySelectorAll('[data-game-term]').forEach(el => {
            el.textContent = scoDisplayName('terms', el.dataset.gameTerm);
        });
        fitMasteryLines(document);
        // Standalone browser sources have no injected Brutal+ policy. The
        // native pages relabel the live row through the sco-language event.
        if (!window.scoSetLiveFactors) {
            renderFactorRow(appReplay.mutators || []);
            document.querySelectorAll('#mutatorinfo [data-mutator]').forEach(card => {
                const label = scoDisplayName('mutators', card.dataset.mutator);
                card.querySelector('.muttop').textContent = label;
                card.querySelector('img').alt = card.querySelector('img').title = label;
            });
        }
    }
    if (document.body.classList.contains('manual-loading')) renderLoading();
    if (lastPlayerStats && showingWinrateStats) renderPlayerStats(lastPlayerStats);
    if (lastUpload !== null && document.getElementById('loader').textContent) renderUpload(lastUpload);
    for (const key of Object.keys(CC)) {
        if (CC[key]) localizeChart(CC[key], key);
    }
    window.dispatchEvent(new Event('sco-language'));
}
scoSetLanguage('en');

//main functionality
setColors(null, null, null, null);
setTimeout(function () {
    connect_to_socket();
    document.getElementById('bgdiv').style.display = 'block';
    document.getElementById('ibgdiv').style.display = 'block';
}, 500);


function connect_to_socket() {
    if (function_is_running) return;
    if (do_not_use_websocket) return;

    function_is_running = true;
    let socket = new WebSocket("ws://localhost:" + PORT);
    socket.onopen = function (e) { };
    socket.onmessage = function (event) {
        if (do_not_use_websocket) {
            socket.onclose = function () { };
            socket.close();
            return
        };
        let data = JSON.parse(event.data);
        if (data == null) return;
        console.log('New event');
        if (data['replaydata'] != null) {
            postGameStatsTimed(data)
        } else if (data['mutatordata'] != null) {
            mutatorInfo(data['data'])
        } else if (data['hideEvent'] != null) {
            hidestats()
        } else if (data['showEvent'] != null) {
            showstats()
        } else if (data['showHideEvent'] != null) {
            showhide()
        } else if (data['uploadEvent'] != null) {
            setTimeout(uploadStatus, 1500, data['response'])
        } else if (data['initEvent'] != null) {
            initColorsDuration(data)
        } else if (data['playerEvent'] != null) {
            showHidePlayerWinrate(data.data)
        } else {
            console.log('unidentified message')
        }
    };

    socket.onclose = function (event) {
        if (event.wasClean) console.log('CLEAN EXIT: ' + event);
        else console.log('UNCLEAN EXIT: ' + event);
        reconnect_to_socket();
    };

    socket.onerror = function (error) {
        console.log('ERROR: ' + error);
        reconnect_to_socket()
    };
}


function reconnect_to_socket(message) {
    console.log('Reconnecting..')
    function_is_running = false;
    setTimeout(function () {
        connect_to_socket();
    }, 1000);
}


function hidePlayerStats() {
    clearTimeout(playerStatsTimer);
    showingWinrateStats = false;
    document.body.classList.remove('ally-visible');
}

function showHidePlayerWinrate(dat) {
    if (showingWinrateStats) hidePlayerStats();
    else playerWinrate(dat);
}

function playerWinrate(dat) {
    if (!Number.isInteger(dat?.n)) return;
    clearTimeout(playerStatsTimer);
    showingWinrateStats = true;
    lastPlayerStats = dat;
    renderPlayerStats(dat);
    document.body.classList.add('ally-visible');
    playerStatsTimer = setTimeout(hidePlayerStats, winrateTime * 1000);
}

// Keep the right-hand replay card below the summary even when a language,
// monitor, or scale change reflows the text while both are visible.
if (gameSurface) {
    new ResizeObserver(([entry]) => {
        document.body.style.setProperty('--ally-height', entry.target.offsetHeight + 'px');
    }).observe(document.getElementById('playerstats'));
}

function renderPlayerStats(dat) {
    const element = document.getElementById('playerstats');
    const zh = document.documentElement.lang === 'zh';
    const games = n => formatCopy(n === 1 ? 'oneGame' : 'games', n);
    const time = seconds => format_length(seconds, false).replace(/^0/, '');
    const short = value => value >= 1000 ? Number((value / 1000).toFixed(1)) + 'k' : Math.round(value);
    let compared = false;
    function row(kind, ...parts) {
        const line = document.createElement('div');
        line.className = kind;
        for (const part of parts.filter(Boolean)) {
            const span = document.createElement('span');
            // Player names and notes are untrusted text, never markup.
            span.textContent = part;
            line.appendChild(span);
        }
        if (line.childElementCount) element.appendChild(line);
        return line;
    }
    function delta(ratio) {
        if (!Number.isFinite(ratio)) return '';
        compared = true;
        const pct = Math.round((ratio - 1) * 100);
        return (pct > 0 ? '+' : pct < 0 ? '' : '±') + pct + '%';
    }
    function metric(label, value, ratio, display = short) {
        if (!Number.isFinite(value)) return '';
        const diff = delta(ratio);
        return label + ' ' + display(value) + (diff ? ' (' + diff + ')' : '');
    }

    element.replaceChildren();
    if (!dat.n && (dat.excluded || dat.known)) {
        row('ally-title', formatCopy('ally', dat.name),
            zh ? '当前统计中没有共同对局' : 'No games together in current stats');
    } else if (!dat.n) {
        row('ally-title', dat.name && !dat.reason
            ? (zh ? `首次与 ${dat.name} 组队，没有历史数据` : `First game with ${dat.name}, no history`)
            : window.cxlAllyMessage(dat.reason || 'no_history', document.documentElement.lang));
    } else {
        row('ally-title', formatCopy('ally', dat.name), games(dat.n), formatCopy('recordWL', dat.wins, dat.n - dat.wins));
    }
    if (showAllyLevel && (dat.n || (dat.name && !dat.reason))) {
        if (dat.level_games > 0 && Number.isInteger(dat.level) && dat.level >= 1 && dat.level <= 5) {
            const count = zh ? dat.level_games : games(dat.level_games);
            const line = row('ally-level', formatCopy('relative', dat.level),
                formatCopy('level' + dat.level), formatCopy('confidence_' + dat.level_confidence, count));
            const scale = line.children[0];
            scale.className = 'ally-scale';
            scale.style.setProperty('--level-fill', (dat.level * 20) + '%');
            if (dat.level_confidence === 'low') scale.style.opacity = '0.68';
            row('ally-disclaimer', formatCopy('levelNote'));
        } else {
            row('ally-level', formatCopy('noEstimate'));
        }
    }
    if (dat.n) {
        const share = Number.isFinite(dat.kill_share) ? Math.round(100 * dat.kill_share) : null;
        row('ally-comparison',
            share != null && formatCopy('pair', formatCopy('killShare'), share + '%', (100 - share) + '%'),
            Number.isFinite(dat.ally_epm) && formatCopy('effectiveApm', Math.round(dat.ally_epm)) +
                (Number.isFinite(dat.epm_norm) ? formatCopy('typicalApm', Math.round(dat.epm_norm)) : ''),
            dat.left > 0 && formatCopy('earlyExit', zh ? dat.left : games(dat.left)));
    }
    if (dat.note) row('ally-note', formatCopy('note', dat.note));
    if (dat.excluded === "archived") row('ally-caption', zh ? '所选这局是归档记录，未计入统计'
        : 'The selected game is archived and is not included in these stats.');
    if (dat.excluded === "difficulty") row('ally-caption', zh ? '这局难度不计入统计'
        : 'This difficulty is not included in these stats.');
    if (dat.excluded === "invalid") row('ally-caption', zh ? '所选这局开局即结束或双方均无操作，未计入统计'
        : 'This game ended immediately or had no activity and is excluded from these stats.');
    if (allyCardDetails && dat.n) {
        const common = (dat.common || []).map(([cmd, n]) => scoDisplayName('terms', cmd) + ' ' + n);
        const last = dat.days === 0 ? formatCopy('today') : dat.days === 1 ? formatCopy('yesterday') :
            formatCopy('daysAgo', dat.days);
        row('ally-history', common.length && formatCopy('frequent', common.join(' · ')),
            dat.days != null && formatCopy('lastGame', last));
        const kills = delta(dat.kill_share_rel);
        row('ally-metrics', metric(formatCopy('army8'), dat.army8, dat.army8_rel),
            metric('APM', dat.apm, dat.apm_rel), kills && formatCopy('killShare') + ' ' + kills);
        const p = dat.performance;
        if (p?.n) {
            row('ally-details', p.n !== dat.n && formatCopy('parsedGames', p.n, dat.n),
                metric(formatCopy('redundant'), p.redundancy, null, v => Math.round(v * 100) + '%'),
                metric(formatCopy('workers6'), p.workers6, p.workers6_rel),
                p.expansion == null ? formatCopy('expansion') + ' ' + formatCopy('none') :
                    metric(formatCopy('expansion'), p.expansion, p.expansion_rel, time),
                metric(formatCopy('afk'), p.afk_count, p.afk_count_rel, v => v + (zh ? ' 次' : '')),
                p.afk_longest > 0 && metric(formatCopy('longest'), p.afk_longest, p.afk_longest_rel, time));
        }
        if (compared) row('ally-caption', formatCopy('compared'));
        if (dat.short_losses) row('ally-history', formatCopy('shortLoss',
            zh ? dat.short_losses : games(dat.short_losses)));
    }
}

function initColorsDuration(data) {
    if (data.game_names) gameNames = data.game_names;
    if (data.showAllyLevel != null) showAllyLevel = !!data.showAllyLevel;
    if (data.allyCardDetails != null) allyCardDetails = !!data.allyCardDetails;
    // Language updates also redraw the active card. Keep its original expiry.
    if (data.language) scoSetLanguage(data.language);
    else if (lastPlayerStats && showingWinrateStats) renderPlayerStats(lastPlayerStats);
    if (data.showMutatorDetails != null) showmutators = !!data.showMutatorDetails;
    if (data.workHeightRatio != null) {
        const clamped = Math.max(0.5, Math.min(1.0, Number(data.workHeightRatio) || 0.96));
        document.documentElement.style.setProperty('--work-h-vh', (clamped * 100).toFixed(2) + 'vh');
    }
    if (data.overlayScale != null && typeof window.setOverlayScale === 'function') {
        window.setOverlayScale(data.overlayScale);
    }
    if (data.overlayTransitions != null) {
        window.__cxlTransitionsMode = String(data.overlayTransitions);
    }
    setColors(data['colors'][0], data['colors'][1], data['colors'][2], data['colors'][3]);
    DURATION = data['duration'];
    show_charts = data['charts']
    UpdateChartsVisibility();
    if (typeof window.scoRefreshMutatorDetails === 'function') {
        window.scoRefreshMutatorDetails();
    } else if (!showmutators) {
        clearMutatorCards();
    }
    console.log('Received init data. Duration: ' + DURATION + 's. Show charts: ' + JSON.stringify(show_charts, null, 2));
}

function UpdateChartsVisibility() {
   document.getElementById('armyChart').style.display = show_charts['army'] ? 'block' : 'none';
   document.getElementById('supplyChart').style.display = show_charts['supply'] ? 'block' : 'none';
   document.getElementById('killedChart').style.display = show_charts['kills'] ? 'block' : 'none';
   document.getElementById('miningChart').style.display = show_charts['collection_rate'] ? 'block' : 'none';
   document.getElementById('mineralsChart').style.display = show_charts['minerals'] ? 'block' : 'none';
   document.getElementById('vespeneChart').style.display = show_charts['vespene'] ? 'block' : 'none';
   document.getElementById('resourcesChart').style.display = show_charts['resources'] ? 'block' : 'none';
   const visibleCount = Array.from(document.querySelectorAll('#charts .chart-flex'))
       .filter(slot => slot.style.display === 'block').length;
   document.getElementById('analysis-panel').classList.toggle('no-series', visibleCount === 0);
} 

function setColors(P1color, P2color, P3color, MasteryColor) {
    if (P1color != null) gP1Color = P1color;
    if (P2color != null) gP2Color = P2color;
    if (P3color != null) gP3Color = P3color;
    const colors = document.documentElement.style;
    colors.setProperty('--p1', gP1Color);
    colors.setProperty('--p2', gP2Color);
    colors.setProperty('--amon', gP3Color);
    colors.setProperty('--mastery', MasteryColor || '#FFDC87');
    const valid = !appReplay || (Number(appReplay.mainkills) + Number(appReplay.allykills)) > 0;
    document.getElementById('killbar1').style.backgroundColor = valid ? gP1Color : '#3a4049';
    document.getElementById('killbar2').style.backgroundColor = valid ? gP2Color : '#3a4049';
    update_charts_colors(gP1Color, gP2Color);
}

function uploadStatus(result) {
    let loader = document.getElementById('loader');

    loader.style.transition = 'opacity 0s';
    loader.style.opacity = '0'
    loader.style.transition = 'opacity 1s';
    loader.innerHTML = ''
    loader.style.opacity = '1';

    lastUpload = result;
    renderUpload(result);
}
function renderUpload(result) {
    const loader = document.getElementById('loader');
    if (result.includes('Success')) {
        loader.style.color = 'rgba(0, 150, 0, 1)';
        loader.textContent = formatCopy('uploaded');
    } else {
        loader.style.color = 'rgba(225, 0, 0, 1)';
        const known = {'Not valid replay for upload': 'invalidUpload', 'Error': 'error'};
        loader.textContent = formatCopy('uploadFailed', known[result] ? formatCopy(known[result]) : result);
    };
}


var mutatorInfoTimers = [];

function clearMutatorCards() {
    mutatorInfoTimers.forEach(function (id) { clearTimeout(id); });
    mutatorInfoTimers = [];
    document.getElementById('mutatorinfo').classList.remove('has-cards');
    document.querySelectorAll('#mutatorinfo > div').forEach(function (card) {
        card.style.display = 'none';
        card.style.opacity = '0';
    });
}

function mutatorIconPath(id) {
    if (typeof window.scoMutatorIconUrl === 'function') return window.scoMutatorIconUrl(id);
    return 'Mutator Icons/' + encodeURIComponent(id) + '.png';
}
function attachMutatorIconFallback(img) {
    if (!img) return;
    img.onerror = function () {
        if (this.dataset.fb) return;
        this.dataset.fb = '1';
        this.src = typeof window.scoMutatorFallbackUrl === 'function'
            ? window.scoMutatorFallbackUrl()
            : 'Mutator Icons/_placeholder.png';
    };
}

function mutatorInfo(data) {
    clearMutatorCards();
    if (!showmutators || !Array.isArray(data)) return;

    let descriptions = typeof mutatorDescriptions !== 'undefined' && mutatorDescriptions || {};
    const cards = [];
    for (let i = 0; i < data.length; i++) {
        var divelement = document.getElementById('mut' + i);
        if (!divelement) break;
        const icon = divelement.querySelector('img');
        icon.dataset.fb = '';
        attachMutatorIconFallback(icon);
        icon.dataset.mutatorId = data[i][0];
        icon.src = mutatorIconPath(data[i][0]);
        icon.alt = icon.title = scoDisplayName('mutators', data[i][0]);
        divelement.dataset.mutator = data[i][0];
        divelement.getElementsByTagName("p")[0].innerHTML = '<span class="muttop"></span><span class="mutvalue"> ' + data[i][1] + '</span><br><span class="mutdesc">' + (descriptions[data[i][0]] || '') + '</span>';
        divelement.querySelector('.muttop').textContent = scoDisplayName('mutators', data[i][0]);
        cards.push(divelement);
    }
    if (!cards.length) return;
    document.getElementById('mutatorinfo').classList.add('has-cards');
    // Render all active factor cards inside the scrollable overlay body when the user opts in.
    cards.forEach(function (card) {
        card.style.display = 'block';
        card.style.opacity = '1';
    });
}
mutatorInfo.clearCards = clearMutatorCards;


function postGameStatsTimed(data) {
    // A replay is an explicit selection. Only visibility events toggle the card.
    postGameStats(data);
}

function renderLoading() {
    text('nodata', (loadingMap ? scoDisplayName('maps', loadingMap) + ' · ' : '') + formatCopy('loading'));
}
function showManualLoading(map) {
    if (!manualReplayPage) return;
    hidestats();
    appReplay = null;
    document.body.classList.add('manual-loading');
    loadingMap = map || '';
    renderLoading();
    document.getElementById('nodata').style.display = 'block';
    document.getElementById('summary').style.display = 'none';
    showstats();
}

// Qt 5's JavaScript callback can precede the Chromium compositor by several
// frames. Mark the new frame behind the native cover, then clear the mark.
let stagedReplayFrame = 0;
function stageReplayFrame(serial, color) {
    stagedReplayFrame = serial;
    let marker = document.getElementById('replay-frame-marker');
    if (!marker) {
        marker = document.createElement('div');
        marker.id = 'replay-frame-marker';
        marker.setAttribute('aria-hidden', 'true');
        marker.style.cssText = 'position:fixed;left:0;top:0;width:6px;height:6px;z-index:2147483647;pointer-events:none';
        document.documentElement.appendChild(marker);
    }
    const images = Array.from(document.querySelectorAll('#stats img[src]'))
        .filter(img => img.getAttribute('src') && !img.complete);
    Promise.all(images.map(img => img.decode().catch(() => {}))).then(() => {
        if (stagedReplayFrame !== serial) return;
        requestAnimationFrame(() => {
            if (stagedReplayFrame === serial) marker.style.backgroundColor = color;
        });
    });
}

function clearReplayFrame(serial) {
    if (stagedReplayFrame !== serial) return;
    if (gameSurface && gameFramePending) {
        gamePhase(!toBeShown ? 'hidden' : gameMotionEnabled || gameHiddenDeadline !== null ? 'armed' : 'shown');
    }
    const marker = document.getElementById('replay-frame-marker');
    if (marker) marker.style.backgroundColor = 'transparent';
}


function format_length(seconds, multiply = true) {
    let gseconds = 0;
    if (multiply) gseconds = Math.round(seconds * 1.4);
    else gseconds = Math.round(seconds);

    let sec = gseconds % 60;
    let min = ((gseconds - sec) / 60) % 60;
    let hr = (gseconds - sec - min * 60) / 3600;

    if (hr > 0) hr += ':';
    else hr = '';

    if (min == 0) min = '00:';
    else if (min < 10) min = '0' + min + ':';
    else min += ':';

    if (sec < 10) sec = '0' + sec;

    return hr + min + sec
}


function fillCommander(id, name, level) {
    text(id, name ? scoDisplayName('terms', name) + (level != null && level < 15 ? ' {' + level + '}' : '') : '');
}

function postGameStats(data) {
    const byId = id => document.getElementById(id);
    appReplay = data;
    document.body.classList.remove('manual-loading');
    document.body.classList.toggle('archive-summary', data.scoArchiveSummary === true);
    document.body.classList.toggle('no-replay-charts', !data.player_stats);
    if (manualReplayPage) document.getElementById('analysis-panel').scrollTo(0, 0);
    byId('nodata').style.display = 'none';
    byId('summary').style.display = 'block';
    byId('card-body').scrollTop = 0;
    last_shown_file = data.file;
    if (data.player_stats != null) plot_charts(data.player_stats);
    if (func_on_new_data != null) func_on_new_data(data);

    renderSummary(data);
    renderPlayerLabels(data);
    const groups = [data.mainUnits, data.allyUnits, data.amon_units];
    // One scale for every table on this replay, including rows outside the
    // configured top-N. The first column has the same width in all three.
    const maximum = groups.reduce((peak, group) => Object.values(group || {}).reduce(
        (highest, unit) => Math.max(highest, Number(unit[2]) || 0), peak), 0);
    ['main', 'ally'].forEach((prefix, i) => {
        const n = i + 1;
        const commander = data[prefix + 'Commander'];
        const portrait = byId('killbar' + n + 'img');
        if (commander) {
            const cName = commander === 'Han & Horner' ? 'Horner' : commander;
            portrait.src = 'Commanders/' + encodeURIComponent(cName) + '.png';
            portrait.style.display = '';
        } else {
            portrait.removeAttribute('src');
            portrait.style.display = 'none';
        }
        text('name' + n, data[prefix]);
        text('CMname' + n, data[prefix]);
        fillicons('CMicons' + n, data[prefix + 'Icons'] || {});
        fillmasteries('CMmastery' + n, data[prefix + 'Masteries'], commander);
        fillunits('CMunits' + n, groups[i], commander, i ? gP2Color : gP1Color, maximum);
    });
    fillunits('CMunits3', groups[2], null, gP3Color, maximum);
    // Refresh only the current frame, without a transition from the previous
    // percentage. Labels are siblings of the fills so 0% is still legible.
    const main = Math.max(0, Number(data.mainkills) || 0);
    const ally = Math.max(0, Number(data.allykills) || 0);
    const total = main + ally;
    const share = total ? 100 * main / total : 50;
    const rounded = total ? Math.round(share) : 0;
    [share, 100 - share].forEach((width, i) => {
        const bar = byId('killbar' + (i + 1));
        bar.style.width = width + '%';
        bar.style.backgroundColor = total ? (i ? gP2Color : gP1Color) : '#3a4049';
        const label = (i && total ? 100 - rounded : rounded) + '%';
        text('percent' + (i + 1), data.scoArchiveSummary ? '' :
            show_player_total_kills ? label + ' (' + (i ? ally : main) + ')' : label);
    });
    renderFactorRow(data.mutators || []);
    showstats();
    if (data.Victory == null) {
        byId('loader').style.opacity = '0';
        text('loader', '');
    }
    if (!window.__cxlManagedAutoHide && gameSurface && data.newReplay === true) {
        // Start Duration at native reveal. Decode time and the compositor
        // handshake do not consume the player's viewing time.
        gameAutoDuration = Math.max(0, DURATION * 1000);
        if (gameFramePending && gameReceivedHidden) gameHiddenDeadline = Date.now() + gameAutoDuration;
        if (!gameFramePending) replayHideTimer = setTimeout(expireGameReplay, gameAutoDuration);
    } else if (!window.__cxlManagedAutoHide && !manualReplayPage && data.newReplay === true) {
        replayHideTimer = setTimeout(hidestats, DURATION * 1000);
    }
}

function renderSummary(data) {
    text('result', resultText(data.result));
    document.getElementById('result').classList.toggle('defeat', /^defeat|loss$/i.test(data.result));
    const length = data.length == null ? '—' : format_length(data.length);
    text('duration', data.scoArchiveSummary ? formatCopy('indexedTime', length) : length);
    text('map', scoDisplayName('maps', data.map_name));
    text('bonus', data.scoArchiveSummary ? '' : formatCopy('bonus', (data.bonus || []).length, bonus_numbers[data.map_name] || '?'));
    document.getElementById('record').style.display = data.fastest ? 'inline' : 'none';
    text('session', data.Victory == null ? '' : formatCopy('session',data.Victory,data.Victory + data.Defeat));
    text('rng', data.Commander == null ? '' : formatCopy('random', scoDisplayName('terms', data.Commander), scoDisplayName('terms', data.Prestige)));
    text('CMname3', formatCopy('amon'));
    text('comp', enemyText(data.comp));
    const difficulty = difficultyText(data.difficulty || '');
    const titles = data.weekly && data.scoWeeklyTitle;
    const lang = document.documentElement.lang;
    let weeklyTitle = '';
    if (titles) {
        if (lang === 'zh') {
            weeklyTitle = (titles.zh && titles.zh !== titles.en)
                ? titles.zh
                : (scoDisplayName('weekly', titles.en) || titles.zh || titles.en || '');
        } else {
            weeklyTitle = titles.en || titles.zh || '';
        }
    }
    text('weekly-title', weeklyTitle);
    document.getElementById('weekly-title').title = weeklyTitle;
    if (data.weekly) text('brutal', formatCopy('weekly', difficulty));
    else if (data.extension > 0 && data.mutators != null) text('brutal', formatCopy('custom', difficulty));
    else if (data['B+'] > 0) text('brutal', formatCopy('brutalPlus', data['B+']));
    else text('brutal', difficulty);
}

function renderFactorRow(ids) {
    const row = document.getElementById('mutators');
    row.textContent = '';
    ids.forEach(id => {
        const item = document.createElement('div');
        item.className = 'factor';
        item.dataset.mutatorId = id;
        const icon = document.createElement('img');
        icon.dataset.mutatorId = id;
        attachMutatorIconFallback(icon);
        icon.src = mutatorIconPath(id);
        icon.alt = icon.title = scoDisplayName('mutators', id);
        const name = document.createElement('span');
        name.textContent = icon.alt;
        item.appendChild(icon);
        item.appendChild(name);
        row.appendChild(item);
    });
}


function showhide() {
    console.log('showhide()');
    if (!toBeShown) showstats();
    else hidestats()
}


function showhide_charts(show) {
    console.log('showhide_charts(' + show + ')');
    const panel = document.getElementById('analysis-panel');
    if (panel) panel.classList.toggle('charts-off', !show);
    // updates visibility and future showing
    if (show) {
        if (toBeShown) document.getElementById('charts').style.opacity = '1';
        document.getElementById('bgdiv').style.width = '100vh';
    } else {
        document.getElementById('charts').style.opacity = '0';
        document.getElementById('bgdiv').style.width = '65vh';
    }
}


function hidestats() {
    clearTimeout(replayHideTimer);
    clearTimeout(messageTimer);
    toBeShown = false;
    document.body.classList.remove('replay-visible');
    clearMutatorCards();
    if (gameSurface) {
        gameAutoDuration = null;
        gameHiddenDeadline = null;
        gamePhase('hidden');
        // Session / random fields provided by this settlement go away with it.
        // Separate upload messages and player win rates keep their own state.
        if (appReplay && appReplay.Victory != null) document.getElementById('session').style.opacity = '0';
        if (appReplay && appReplay.Commander != null) document.getElementById('rng').style.opacity = '0';
        return;
    }
    document.getElementById('stats').style.right = '-100vw';
    document.getElementById('bgdiv').style.opacity = '0';
    document.getElementById('loader').style.opacity = '0';
    document.getElementById('session').style.opacity = '0';
    document.getElementById('rng').style.opacity = '0';
    document.getElementById('charts').style.opacity = '0';
    messageTimer = setTimeout(function () {
        document.getElementById('session').innerHTML = '';
        document.getElementById('rng').innerHTML = '';
        document.getElementById('loader').style.opacity = '0';
        document.getElementById('loader').innerHTML = ''
    }, 1000)
}


function showstats() {
    clearTimeout(replayHideTimer);
    clearTimeout(messageTimer);
    toBeShown = true;
    if (gameSurface) {
        gameAutoDuration = null;
        gameHiddenDeadline = null;
        if (!gameFramePending) enterGameReplay();
    }
    document.body.classList.add('replay-visible');
    document.getElementById('stats').style.opacity = '1';
    document.getElementById('stats').style.right = 'var(--edge)';
    document.getElementById('bgdiv').style.opacity = '1';
    if (show_charts) document.getElementById('charts').style.opacity = '1';
    messageTimer = setTimeout(function () { document.getElementById('session').style.opacity = '0.6'; document.getElementById('rng').style.opacity = '1' }, 1000)
}

function fill(el, dat) {
    document.getElementById(el).innerHTML = dat;
}

function fitMasteryLines(root) {
    const scope = root || document;
    const containers = scope.classList && scope.classList.contains('mastery-pairs')
        ? [scope]
        : Array.from(scope.querySelectorAll('.mastery-pairs'));

    containers.forEach(box => {
        const pairs = Array.from(box.querySelectorAll(':scope > .mastery-pair'));
        if (!pairs.length) return;
        const totalWidth = box.clientWidth;
        if (totalWidth <= 0) return;

        const pairGap = parseFloat(getComputedStyle(pairs[0]).columnGap) || 8;
        const avail = Math.max(40, totalWidth - pairGap);

        // Step 1: reset inline styles and collapse columns briefly to measure exact unclipped natural width
        const rows = pairs.map(pair => {
            const cells = Array.from(pair.querySelectorAll(':scope > .mastery-cell'));
            pair.style.gridTemplateColumns = '1px 1px';
            cells.forEach(cell => {
                const pw = cell.querySelector('.power');
                if (pw) {
                    pw.style.fontSize = '';
                    pw.dataset.shrunk = '0';
                    pw.dataset.ellipsized = '0';
                    pw.title = pw.textContent || '';
                }
            });
            return { pair, cells };
        });

        // Measure natural full width of each cell at base font size
        let maxL = 0;
        let maxR = 0;
        const nat = rows.map(({ cells }) => {
            const measure = (cell) => {
                if (!cell) return 0;
                const pts = cell.querySelector('.points');
                const pw = cell.querySelector('.power');
                const ptsW = pts ? pts.getBoundingClientRect().width : 0;
                const ml = pw ? (parseFloat(getComputedStyle(pw).marginLeft) || 3) : 0;
                const textW = pw ? pw.scrollWidth : 0;
                return Math.ceil(ptsW + ml + textW) + 2;
            };
            const lW = measure(cells[0]);
            const rW = measure(cells[1]);
            if (lW > maxL) maxL = lW;
            if (rW > maxR) maxR = rW;
            return { lW, rW };
        });

        // Step 2: if all 3 sets fit vertically aligned at 100% base font, align all 3 rows cleanly
        if (maxL + maxR <= avail) {
            const slack = avail - maxL - maxR;
            const leftCol = Math.ceil(maxL + slack * 0.45);
            rows.forEach(({ pair }) => {
                pair.style.gridTemplateColumns = leftCol + 'px minmax(0, 1fr)';
            });
            return;
        }

        // Step 3: adaptive per-row proportional split + per-item shrink (floor 80% of base font)
        rows.forEach(({ pair, cells }, idx) => {
            const { lW, rW } = nat[idx];
            let leftCol;
            if (lW + rW <= avail) {
                leftCol = Math.ceil(lW + (avail - lW - rW) * 0.45);
            } else if (lW <= avail * 0.46) {
                // Keep shorter left item unshrunk; give remaining space to long right item
                leftCol = lW;
            } else if (rW <= avail * 0.46) {
                // Keep shorter right item unshrunk; give remaining space to long left item
                leftCol = Math.max(40, Math.floor(avail - rW));
            } else {
                // Both items are wide: split proportionally to natural widths
                leftCol = Math.max(40, Math.min(avail - 40, Math.round(avail * (lW / (lW + rW)))));
            }
            pair.style.gridTemplateColumns = leftCol + 'px minmax(0, 1fr)';

            // Shrink ONLY the overflowing item(s), down to 80% minimum floor
            cells.forEach(cell => {
                const pw = cell && cell.querySelector('.power');
                if (!pw) return;
                const cw = pw.clientWidth;
                if (cw <= 0) return;
                if (pw.scrollWidth > cw + 0.5) {
                    const basePx = parseFloat(getComputedStyle(pw).fontSize) || 12;
                    const minPx = basePx * 0.80;
                    const ratio = cw / pw.scrollWidth;
                    const targetPx = Math.max(minPx, Math.floor(basePx * ratio * 10) / 10);
                    pw.style.fontSize = targetPx + 'px';
                    pw.dataset.shrunk = '1';
                    if (pw.scrollWidth > pw.clientWidth + 0.5) {
                        pw.dataset.ellipsized = '1';
                    }
                }
            });
        });
    });
}
window.cxlFitAllMasteries = () => fitMasteryLines(document);
window.addEventListener('resize', () => fitMasteryLines(document));

function fillmasteries(el, dat, commander) {
    const holder = document.getElementById(el);
    holder.textContent = '';
    const names = masteryNames[commander];
    if (!names || !Array.isArray(dat) || !dat.some(Number)) return;
    const pairsBox = document.createElement('div');
    pairsBox.className = 'mastery-pairs';
    for (let rowIdx = 0; rowIdx < 6 && rowIdx < names.length; rowIdx += 2) {
        const pair = document.createElement('div');
        pair.className = 'mastery-pair';
        for (let offset = 0; offset < 2; offset++) {
            const index = rowIdx + offset;
            if (index >= names.length || index >= dat.length) break;
            const points = dat[index];
            const item = document.createElement('div');
            item.className = 'mastery-cell' + (points ? '' : ' zero');
            const score = document.createElement('span');
            score.className = 'points';
            score.textContent = points;
            const power = document.createElement('span');
            power.className = 'power';
            setGameTerm(power, names[index]);
            power.title = power.textContent;
            item.appendChild(score);
            item.appendChild(power);
            pair.appendChild(item);
        }
        pairsBox.appendChild(pair);
    }
    holder.appendChild(pairsBox);
    fitMasteryLines(pairsBox);
}

function unitSortNum(v) {
    if (typeof v === 'number' && !Number.isNaN(v)) return v;
    if (v == null || v === '' || v === '-') return -1;
    const n = Number(v);
    return Number.isNaN(n) ? -1 : n;
}

function fillunits(el, dat, commander, color, maximum) {
    const holder = document.getElementById(el);
    holder.textContent = '';
    const rows = Object.entries(dat || {})
        .filter(([, u]) => (Number(u[2]) || 0) >= minimum_kills)
        .sort(([nameA, uA], [nameB, uB]) => {
            const kDiff = (Number(uB[2]) || 0) - (Number(uA[2]) || 0);
            if (kDiff !== 0) return kDiff;
            const mDiff = unitSortNum(uB[0]) - unitSortNum(uA[0]);
            if (mDiff !== 0) return mDiff;
            return String(nameA).localeCompare(String(nameB), 'en');
        });
    const visible = maxUnits < 0 ? rows : rows.slice(0, maxUnits);
    if (!visible.length) return;
    const table = document.createElement('table');
    const heading = table.createTHead().insertRow();
    ['unit', 'share', 'kills', 'made', 'lost'].forEach(key => {
        const cell = document.createElement('th');
        cell.scope = 'col';
        cell.dataset.copy = key;
        cell.textContent = formatCopy(key);
        heading.appendChild(cell);
    });
    const body = table.createTBody();
    for (let [name, unit] of visible) {
        if (name === 'Stalker' && commander === 'Alarak') name = 'Slayer';
        if (name === 'Sentinel' && commander === 'Fenix') name = 'Legionnaire';
        const row = body.insertRow();
        const first = row.insertCell();
        const bar = document.createElement('span');
        bar.className = 'unitkillbg';
        bar.style.width = (maximum > 0 ? 100 * unit[2] / maximum : 0) + '%';
        const label = document.createElement('span');
        label.className = 'unitname';
        setGameTerm(label, name);
        first.appendChild(bar);
        first.appendChild(label);
        [Math.round(100 * unit[3]) + '%', unit[2], unit[0], unit[1]].forEach(value => {
            row.insertCell().textContent = value;
        });
    }
    holder.appendChild(table);
}


function fillicons(el, data) {
    let text = '';
    for (let [key, value] of Object.entries(data)) {
        if (key == 'outlaws') {
            for (i = 0; i < data['outlaws'].length; i++) {
                text = text + '<img src="Icons/' + data['outlaws'][i] + '.png">';
            }

        } else if ((['hfts', 'tus', 'propagators', 'voidrifts', 'turkey', 'voidreanimators', 'deadofnight', 'minesweeper', 'missilecommand'].includes(key)) && (value > 0)) {
            text = text + '<img src="Icons/' + key + '.png"> <span class="icontext">' + value + '</span>';

        } else if ((key == 'killbots') && (value > 0)) {
            text = text + '<img src="Icons/' + key + '.png"> <span class="icontext killbotkills">-' + value + '</span>';

        } else if (value > 0) {
            text = text + '<img src="Icons/' + key + '.png"> <span class="icontext iconcreated">+' + value + '</span>';
        }
    }
    document.getElementById(el).innerHTML = text
}



// Large custom row limits remain readable in a click-through overlay. Page
// through the lower section while keeping the result and kill split fixed.
setInterval(function () {
    if (!toBeShown || manualReplayPage || document.body.classList.contains('wv2-interactive')) return;
    const body = document.getElementById('card-body');
    if (body.scrollHeight <= body.clientHeight + 1) return;
    const end = body.scrollHeight - body.clientHeight;
    body.scrollTop = body.scrollTop >= end - 1 ? 0 : Math.min(end, body.scrollTop + body.clientHeight * .85);
}, 8000);
