// Chart.js renders text on canvas, outside CSS inheritance.
const overlayStyle = getComputedStyle(document.documentElement);
const overlayFont = overlayStyle.getPropertyValue('--overlay-font').trim();
// Chromium 83 canvas lacks tabular-nums. Classic Segoe UI has tabular digits by default.
const chartNumberFont = overlayStyle.getPropertyValue('--chart-number-font').trim();
Chart.defaults.font.family = overlayFont;

function getChartScale() {
  const vhFactor = (window.innerHeight || 1079) / 1079;
  const userScale = Number(window.__ovScale) || 1.0;
  return Math.max(0.65, vhFactor * userScale);
}

function makeAxisTicks(s) {
  return {
    color: '#b9bec5',
    font: { family: chartNumberFont, size: Math.round(12 * s * 10) / 10 },
    maxRotation: 0,
    minRotation: 0,
    padding: Math.max(2, Math.round(4 * s))
  };
}

// Replay samples are ten game seconds apart. Keep the same clock grid in each plot.
function timeTicks(axis) {
  const s = getChartScale();
  const slots = Math.max(2, Math.min(9, Math.floor(axis.width / Math.max(48, 70 * s))));
  const seconds = axis.max - axis.min;
  const unit = [10, 20, 30, 60, 120, 180, 300, 600, 900, 1800, 3600]
      .find(step => seconds / step <= slots) || Math.ceil(seconds / slots / 3600) * 3600;
  const ticks = [];
  for (let at = 0; at <= axis.max; at += unit) ticks.push({value: at});
  axis.ticks = ticks;
}

var CC = { // All charts
  'army': null,
  'supply': null,
  'killed': null,
  'mining': null,
  'minerals': null,
  'vespene': null,
  'resources': null,
}

function generate_datasets(replay_data, type) {
  if (type == 'resources') {
    return [
      {
        data: replay_data[1]['minerals'],    
        label: replay_data[1]['name'] + ' ' + formatCopy('minerals'),    
        borderColor: gP1Color,
      },
      {
        data: replay_data[1]['vespene'],    
        label: replay_data[1]['name'] + ' ' + formatCopy('vespene'),
        borderColor: gP1Color,
        borderDash: [8, 8],
      },
      {
        data: replay_data[2]['minerals'],    
        label: replay_data[2]['name'] + ' ' + formatCopy('minerals'),    
        borderColor: gP2Color,    
      },
      {
        data: replay_data[2]['vespene'],    
        label: replay_data[2]['name'] + ' ' + formatCopy('vespene'),
        borderColor: gP2Color,    
        borderDash: [8, 8],
      },
    ]
  }
  return [
    {
      data: replay_data[1][type],    
      label: replay_data[1]['name'],    
      borderColor: gP1Color,    
    },
    {
      data: replay_data[2][type],    
      label: replay_data[2]['name'],    
      borderColor: gP2Color,    
    },
  ]
}

function generate_config(replay_data, x_data, type) {
  // generates config for a chart based on new data
  const c_title = formatCopy(type);
  const s = getChartScale();
  const ticksBase = makeAxisTicks(s);
  let data = {
    labels: x_data,
    datasets: generate_datasets(replay_data, type),
  };

  let config = {
    type: 'line',
    data: data,
    options: {
      responsive: true,
      maintainAspectRatio: false,
      animation: false,
      events: [],
      layout: {padding: {left: Math.round(6 * s), right: Math.round(10 * s), bottom: Math.round(2 * s)}},
      datasets: {line: {pointRadius: 0, borderWidth: Math.max(1.5, Math.round(2 * s * 10) / 10)}},
      plugins: {
        legend: {display: false},
        title: {
          display: true,
          align: 'start',
          text: c_title,
          color: '#ebe8e2',
          font: {family: overlayFont, size: Math.round(14 * s * 10) / 10, weight: '600'},
          padding: {top: Math.round(8 * s), bottom: Math.round(5 * s)}
        }
      },
      scales: {
        x: {
          type: 'linear',
          min: 0,
          bounds: 'data',
          afterBuildTicks: timeTicks,
          ticks: {...ticksBase, autoSkip: false, callback: value => format_length(value, false)},
          grid: {color: '#343940', borderColor: '#535a63', tickLength: Math.max(2, Math.round(3 * s))}
        },
        y: {
          beginAtZero: true,
          // Reserve one gutter for all plots, including five-digit resource totals.
          afterFit: scale => {scale.width = Math.round(55 * getChartScale());},
          ticks: {...ticksBase, maxTicksLimit: 5, precision: 0},
          grid: {color: '#3b4149', borderColor: '#535a63', tickLength: Math.max(2, Math.round(3 * s))}
        }
      }
    }
  }
  return config
}

function applyChartScale(chart) {
  if (!chart) return;
  const s = getChartScale();
  const tickFont = Math.round(12 * s * 10) / 10;
  const titleFont = Math.round(14 * s * 10) / 10;
  const pad = Math.max(2, Math.round(4 * s));
  chart.options.layout.padding = {left: Math.round(6 * s), right: Math.round(10 * s), bottom: Math.round(2 * s)};
  chart.options.datasets.line.borderWidth = Math.max(1.5, Math.round(2 * s * 10) / 10);
  chart.options.plugins.title.font.size = titleFont;
  chart.options.plugins.title.padding = {top: Math.round(8 * s), bottom: Math.round(5 * s)};
  chart.options.scales.x.ticks.font.size = tickFont;
  chart.options.scales.x.ticks.padding = pad;
  chart.options.scales.y.ticks.font.size = tickFont;
  chart.options.scales.y.ticks.padding = pad;
  chart.resize();
  chart.update('none');
}

window.cxlRescaleCharts = function () {
  for (let key of Object.keys(CC)) {
    if (CC[key]) applyChartScale(CC[key]);
  }
};
window.addEventListener('resize', () => {
  window.cxlRescaleCharts();
});

function chartDescription(canvas, type) {
  const axes = formatCopy('chartAxes', formatCopy(type));
  canvas.setAttribute('role', 'img');
  canvas.setAttribute('aria-label', axes);
  canvas.title = axes;
}

function localizeChart(chart, type) {
  chart.options.plugins.title.text = formatCopy(type);
  chartDescription(chart.canvas, type);
  if (type === 'resources' && appReplay && appReplay.player_stats) {
    const players = appReplay.player_stats;
    chart.data.datasets.forEach((dataset, i) => {
      dataset.label = players[i < 2 ? 1 : 2].name + ' ' + formatCopy(i % 2 ? 'vespene' : 'minerals');
    });
  }
  chart.update();
}

function update_chart(chart, replay_data, x_data, type) {
  // Updates an existing chart with new data
  chart.data.datasets = generate_datasets(replay_data, type);
  chart.data.labels = x_data;
  chart.update()
}


function plot_chart(replay_data, x_data, type) {
  if (CC[type] == null) {
    // Either create new 
    let config = generate_config(replay_data, x_data, type);
    let chart_name = type + 'Chart';
    let ctx = document.querySelector(`#${chart_name} canvas`).getContext('2d');
    chartDescription(ctx.canvas, type);
    CC[type] = new Chart(ctx, config);
  } else {
    // Or update existing
    update_chart(CC[type], replay_data, x_data, type)
  }
}


function plot_charts(replay_data) {
  // Generate x_data (every 10s)
  let x_data = [];
  for (let i = 0; i < replay_data[1]['army'].length; i++) {
    x_data.push(i * 10);
  }
  // Plot all charts (or update)
  for (let key of Object.keys(CC)) {
    plot_chart(replay_data, x_data, key);
  }
}


function update_charts_colors(p1color, p2color) {
  // Updates charts with new colors for player 1 and 2
  if (CC.army == null) return;
  for (let key of Object.keys(CC)) {
    const datasets = CC[key].data.datasets;
    datasets.forEach((series, index) => {
      series.borderColor = index < datasets.length / 2 ? p1color : p2color;
    });
    CC[key].update()
  }
}