// Use SCO's existing icon row and description cards, with the selected interface language.
(function () {
    if (typeof window.postGameStats !== 'function' || typeof window.showstats !== 'function') return;
    if (window.scoSetLiveFactors) return;
    var factors = [];
    var originalHTML = null;
    var ordinaryBrutalReplay = false;
    var infoTimers = [];
    function clearInfoTimers() {
        infoTimers.forEach(function (id) {window.clearTimeout(id);});
        infoTimers = [];
    }
    function hideLiveInfo() {
        clearInfoTimers();
        if (originalInfo && originalInfo.clearCards) {
            originalInfo.clearCards();
            return;
        }
        document.querySelectorAll('#mutatorinfo > div').forEach(function (card) {
            card.style.opacity = '0';
            card.style.display = 'none';
        });
    }
    var lastStatus = null;
    var englishDescriptions = Object.assign({}, window.mutatorDescriptions || {});
    var englishStatus = {
        '种子复算':'Seed reconstruction', '待核对':'Needs review', '结算记录':'Score summary', '录像编号':'Replay indices', '已核全':'Verified',
        '实战截图':'Screenshot', '实战已识别':'Observed', '部分识别':'Partial',
        '未录':'Not recorded', '待读取':'Pending', '历史记录':'Saved history'
    };
    var englishNote = {
        '根据录像随机种子复算。':'Reconstructed from the replay random seed.',
        '此版本/地图组合已用参考录像核验。':'This build and map combination was checked against reference replays.',
        '此版本/地图组合尚无游戏内标准答案。':'This build and map combination has no in-game reference result yet.',
        '录像事件与复算名单冲突，待核对。':'Replay events conflict with the reconstructed list. Review is needed.',
        '根据录像随机种子复算，已验证 98370 的三张地图。':'Reconstructed from the replay random seed. Verified on three maps in build 98370.',
        '仅显示历史记录中已保存的因子。匹配的录像文件缺失。':'Only factors saved in this historical record are available. The matching replay file is missing.',
        '来源：同局双方结算的四个因子编号槽。':'Source: the four end-of-game factor slots.',
        '来源：录像写入的重试因子编号。':'Source: the retry indices stored in the replay.',
        '来源：录像原生因子 index。':'Source: the factor indices stored in the replay.',
        '已核对本局地图和模组版本。已识别因子达到该难度的因子数量或点数上限。':'The map and mod version were verified. Identified factors reach the difficulty limit.',
        '来源：已与本局核对的完整实战因子图标栏。':'Source: the complete in-game icon row matched to this replay.',
        '实战图标与录像事件已达到本局难度的因子数量或点数上限。':'Observed icons and replay events reach the difficulty limit.',
        '来源：本局实战图标和录像事件。可能还有未识别的因子。':'Source: in-game icons and replay events. Other factors may be unknown.',
        '已从本局实战截图中核对可见图标。其余因子未知。':'Visible icons were verified against the game screenshot. Other factors are unknown.',
        '录像中有这些因子专属的单位或科技升级事件，其余因子未知。':'Replay events include units or upgrades unique to these factors. Other factors are unknown.'
    };
    function chinese() { return /^zh/i.test(document.documentElement.lang || ''); }
    function factorText(id) {
        var item = (window.scoFactorLabels || {})[id] || {};
        if (!englishDescriptions[id] && window.mutatorDescriptions && window.mutatorDescriptions[id] !== item.description) {
            englishDescriptions[id] = window.mutatorDescriptions[id];
        }
        return {
            name: typeof window.scoDisplayName === 'function' ? window.scoDisplayName('mutators', id) : id,
            description: (chinese() && item.description) || item.description_en || englishDescriptions[id] || ''
        };
    }
    var originalInfo = window.mutatorInfo;
    if (typeof originalInfo === 'function') {
        window.mutatorInfo = function (data) {
            if ((typeof toBeShown !== 'undefined' && !toBeShown) ||
                    (typeof showmutators !== 'undefined' && !showmutators)) {
                hideLiveInfo();
                return;
            }
            var labels = window.scoFactorLabels || {};
            window.mutatorDescriptions = window.mutatorDescriptions || {};
            Object.keys(labels).forEach(function (id) {
                window.mutatorDescriptions[id] = factorText(id).description;
            });
            var result;
            if (originalInfo.clearCards) {
                result = originalInfo.apply(this, arguments);
            } else {
                // Older and custom layouts may schedule card changes without exposing the timers.
                hideLiveInfo();
                var nativeTimeout = window.setTimeout;
                window.setTimeout = function () {
                    var id = nativeTimeout.apply(window, arguments);
                    infoTimers.push(id);
                    return id;
                };
                try {result = originalInfo.apply(this, arguments);}
                finally {window.setTimeout = nativeTimeout;}
            }
            data.forEach(function (entry, i) {
                var card = document.getElementById('mut' + i), label = factorText(entry[0]);
                if (!card || !label) return;
                card.dataset.mutator = entry[0];
                var name = card.querySelector('.muttop'), description = card.querySelector('.mutdesc');
                if (name) name.textContent = label.name;
                if (description) description.textContent = label.description;
                var icon = card.querySelector('img');
                var path = typeof window.scoMutatorIconUrl === 'function'
                    ? window.scoMutatorIconUrl(entry[0])
                    : ('Mutator Icons/' + encodeURIComponent(entry[0]) + '.png');
                if (icon) {
                    icon.dataset.mutatorId = entry[0];
                    if (icon.getAttribute('src') !== path) {
                        icon.dataset.fb = '';
                        icon.src = path;
                    }
                    icon.alt = icon.title = label.name;
                }
            });
            return result;
        };
    }
    var originalShow = window.showstats, originalHide = window.hidestats;
    if (typeof originalShow === 'function') {
        window.showstats = function () {
            var result = originalShow.apply(this, arguments);
            if (factors.length) window.mutatorInfo(factors.map(function (f) {return [f.id, ''];}));
            return result;
        };
    }
    if (typeof originalHide === 'function') {
        window.hidestats = function () {
            hideLiveInfo();
            return originalHide.apply(this, arguments);
        };
    }
    function localize() {
        document.querySelectorAll('#mutators img').forEach(function (icon) {
            var id = icon.dataset.mutatorId
                || (icon.parentElement && icon.parentElement.dataset && icon.parentElement.dataset.mutatorId)
                || decodeURIComponent(icon.getAttribute('src').split('/').pop()).replace(/\.png$/i, '');
            var copy = factorText(id);
            icon.alt = copy.name;
            icon.title = copy.name + (copy.description ? ' · ' + copy.description : '');
            var caption = icon.parentElement && icon.parentElement.querySelector('span');
            if (icon.parentElement && icon.parentElement.className === 'factor' && caption) caption.textContent = copy.name;
        });
        document.querySelectorAll('#mutatorinfo [data-mutator]').forEach(function (card) {
            var copy = factorText(card.dataset.mutator);
            var name = card.querySelector('.muttop'), desc = card.querySelector('.mutdesc'), icon = card.querySelector('img');
            if (name) name.textContent = copy.name;
            if (desc) desc.textContent = copy.description;
            if (icon) icon.alt = icon.title = copy.name;
        });
    }
    function apply() {
        var row = document.getElementById('mutators');
        if (!row || !factors.length) return;
        if (originalHTML === null) originalHTML = row.innerHTML;
        if (typeof window.renderFactorRow === 'function') {
            window.renderFactorRow(factors.map(function (f) {return f.id;}));
        } else {
            row.innerHTML = '';
            factors.forEach(function (factor) {
                var icon = document.createElement('img');
                icon.dataset.mutatorId = factor.id;
                icon.src = typeof window.scoMutatorIconUrl === 'function'
                    ? window.scoMutatorIconUrl(factor.id)
                    : ('Mutator Icons/' + encodeURIComponent(factor.id) + '.png');
                row.appendChild(icon);
            });
        }
    }
    var originalPost = window.postGameStats;
    if (typeof originalPost === 'function') {
        window.postGameStats = function () {
            // A replay event owns this row. Never paint the last live game's
            // factors over another replay, including a replay with no factors.
            factors = [];
            originalHTML = null;
            hideLiveInfo();
            var data = arguments[0] || {};
            ordinaryBrutalReplay = data['B+'] > 0 && !data.weekly && !(data.extension > 0);
            var result = originalPost.apply(this, arguments);
            var row = document.getElementById('mutators');
            originalHTML = row ? row.innerHTML : null;
            var labels = window.scoFactorLabels || {};
            window.scoSetReplayFactors((data.mutators || []).map(function (id) {
                var item = factorText(id);
                return {id:id, name:item.name, description:item.description};
            }));
            window.scoSetReplayFactorStatus(data);
            localize();
            return result;
        };
    }
    window.scoSetLiveFactors = function (next) {
        var previous = factors.map(function (f) {return f.id;}).join('|');
        factors = next || [];
        var row = document.getElementById('mutators');
        if (!factors.length) {
            if (row && originalHTML !== null) row.innerHTML = originalHTML;
            originalHTML = null;
            if (previous) hideLiveInfo();
        } else apply();
        localize();
        if (factors.length && previous !== factors.map(function (f) {return f.id;}).join('|')
                && typeof toBeShown !== 'undefined' && toBeShown
                && typeof window.mutatorInfo === 'function') {
            window.mutatorInfo(factors.map(function (f) {return [f.id, ''];}));
        }
    };
    window.scoSetReplayFactors = window.scoSetLiveFactors;
    window.scoSetReplayFactorStatus = function (data) {
        lastStatus = data;
        var label = document.getElementById('brutal');
        if (!label || !data) return;
        var row = document.getElementById('mutators');
        if (!ordinaryBrutalReplay || !(data['B+'] > 0)) {
            label.title = '';
            if (row) row.title = '';
            return;
        }
        var status = data.scoFactorStatus || '';
        if (!chinese()) status = englishStatus[status] || status;
        label.textContent = (chinese() ? '残酷+' : 'Brutal+') + data['B+'] + (status ? ' · ' + status : '');
        label.title = data.scoFactorNote || (data.scoFactorSource === 'retry_indexes'
            ? '来源：录像原生因子 index。' : '');
        if (!chinese()) {
            if (label.title.indexOf('根据录像随机种子复算。') === 0) {
                label.title = label.title.split('。').filter(Boolean).map(function (part) {
                    return englishNote[part + '。'] || part;
                }).join(' ');
            } else {
                label.title = englishNote[label.title] || label.title;
            }
        }
        else if (label.title === '来源：录像原生因子 index。') label.title = '来源：录像内的突变因子编号。';
        if (row) row.title = label.title;
    };
    window.scoRefreshMutatorDetails = function () {
        if (typeof showmutators !== 'undefined' && showmutators && factors.length
                && typeof toBeShown !== 'undefined' && toBeShown
                && typeof window.mutatorInfo === 'function') {
            window.mutatorInfo(factors.map(function (f) {return [f.id, ''];}));
        } else {
            hideLiveInfo();
        }
    };
    window.addEventListener('sco-language', function () {
        localize();
        if (lastStatus) window.scoSetReplayFactorStatus(lastStatus);
    });
})();
