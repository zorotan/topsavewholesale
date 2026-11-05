/* Top Save Wholesale — scan-to-price lookup */
(function () {
  'use strict';

  var DATA_URL = 'assets/data/products.json';
  var byCode = null; // normalized barcode/item-code -> product record

  var els = {
    startBtn: document.getElementById('scanStartBtn'),
    stopBtn: document.getElementById('scanStopBtn'),
    reader: document.getElementById('reader'),
    video: document.getElementById('scanVideo'),
    status: document.getElementById('scanStatus'),
    result: document.getElementById('scanResult'),
    manualForm: document.getElementById('manualForm'),
    manualInput: document.getElementById('manualInput')
  };

  var stream = null;
  var scanning = false;
  var canvas = document.createElement('canvas');

  function normalize(code) {
    // Leading zeros dropped so UPC-A (12) and EAN-13 (0 + 12) forms of one barcode match.
    return String(code || '').trim().toUpperCase().replace(/^0+(?=\d)/, '');
  }

  function loadData() {
    if (byCode) return Promise.resolve(byCode);
    return fetch(DATA_URL, { cache: 'no-cache' })
      .then(function (r) {
        if (!r.ok) throw new Error('failed to load product data');
        return r.json();
      })
      .then(function (list) {
        byCode = new Map();
        list.forEach(function (item) {
          if (item.barcode) byCode.set(normalize(item.barcode), item);
          byCode.set(normalize(item.itemCode), item);
        });
        return byCode;
      });
  }

  function money(v) {
    return v == null ? 'Not set' : 'RM ' + v.toFixed(2);
  }

  function escapeHtml(s) {
    return String(s).replace(/[&<>"']/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
    });
  }

  function renderResult(item, rawCode) {
    if (!item) {
      els.result.innerHTML =
        '<div class="scan-card scan-card-empty">' +
        '<p>No match found for <strong>' + escapeHtml(rawCode) + '</strong>.</p>' +
        '<p>Try scanning again, or ask a staff member for help.</p>' +
        '</div>';
      return;
    }

    var imgHtml = item.image
      ? '<img src="' + item.image + '" alt="' + escapeHtml(item.description) + '">'
      : '<div class="scan-card-noimg">No photo</div>';

    els.result.innerHTML =
      '<div class="scan-card">' +
      imgHtml +
      '<div class="scan-card-body">' +
      '<p class="scan-card-code">' + escapeHtml(item.itemCode) + '</p>' +
      '<h3>' + escapeHtml(item.description) + '</h3>' +
      '<div class="scan-card-prices">' +
      '<div><span>Price 1</span><strong>' + money(item.price1) + '</strong></div>' +
      '<div><span>Price 2</span><strong>' + money(item.price2) + '</strong></div>' +
      '</div>' +
      '</div>' +
      '</div>';

    els.result.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
  }

  function lookup(rawCode) {
    var code = normalize(rawCode);
    setStatus('Looking up ' + rawCode + '...');
    loadData()
      .then(function (map) {
        renderResult(map.get(code) || null, rawCode);
        setStatus('');
      })
      .catch(function () {
        setStatus('Could not load product data. Check your connection and try again.');
      });
  }

  function setStatus(msg) {
    if (els.status) els.status.textContent = msg;
  }

  function stopScanning() {
    scanning = false;
    if (stream) {
      stream.getTracks().forEach(function (t) { t.stop(); });
      stream = null;
    }
    if (els.video) els.video.srcObject = null;
    if (els.reader) els.reader.hidden = true;
    if (els.startBtn) els.startBtn.hidden = false;
    if (els.stopBtn) els.stopBtn.hidden = true;
  }

  // zxing-wasm reads QR and 1D barcodes; the decoder bundled with html5-qrcode
  // failed on some valid QR codes (e.g. "SCALE-HK-8003").
  function decodeLoop() {
    if (!scanning) return;
    var v = els.video;
    if (v.videoWidth) {
      var scale = Math.min(1, 1280 / v.videoWidth);
      canvas.width = Math.round(v.videoWidth * scale);
      canvas.height = Math.round(v.videoHeight * scale);
      var ctx = canvas.getContext('2d', { willReadFrequently: true });
      ctx.drawImage(v, 0, 0, canvas.width, canvas.height);
      ZXingWASM.readBarcodes(ctx.getImageData(0, 0, canvas.width, canvas.height), {
        tryHarder: true,
        maxNumberOfSymbols: 1
      }).then(function (found) {
        if (!scanning) return;
        if (found.length) {
          stopScanning();
          lookup(found[0].text);
        } else {
          setTimeout(decodeLoop, 100);
        }
      }).catch(function () { setTimeout(decodeLoop, 300); });
    } else {
      setTimeout(decodeLoop, 100);
    }
  }

  function startScanning() {
    if (typeof ZXingWASM === 'undefined') {
      setStatus('Scanner failed to load. Check your connection, or use manual entry below.');
      return;
    }

    els.reader.hidden = false;
    els.startBtn.hidden = true;
    els.stopBtn.hidden = false;
    setStatus('Starting camera...');

    navigator.mediaDevices.getUserMedia({
      video: {
        facingMode: { ideal: 'environment' },
        width: { ideal: 1920 },
        height: { ideal: 1080 }
      }
    }).then(function (s) {
      stream = s;
      els.video.srcObject = s;
      return els.video.play();
    }).then(function () {
      scanning = true;
      setStatus('Point your camera at a barcode or QR code.');
      decodeLoop();
    }).catch(function () {
      setStatus('Could not access the camera. Check camera permission, or use manual entry below.');
      stopScanning();
    });
  }

  if (els.startBtn) els.startBtn.addEventListener('click', startScanning);
  if (els.stopBtn) els.stopBtn.addEventListener('click', stopScanning);

  if (els.manualForm) {
    els.manualForm.addEventListener('submit', function (e) {
      e.preventDefault();
      var code = els.manualInput.value.trim();
      if (!code) return;
      lookup(code);
    });
  }

  // Warm the cache in the background so the very first scan resolves instantly.
  loadData().catch(function () {});
})();
