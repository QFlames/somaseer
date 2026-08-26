// Rule-based cough detection using the Web Audio API.
// No ML — this looks for short, loud amplitude spikes (transients),
// which is a reasonable proxy for cough/sneeze-like sounds picked up
// by the microphone during a short recording window.

let coughCount = 0;
let listening = false;

async function startCoughListen(durationSeconds = 6) {
  const statusEl = document.getElementById("cough-status");
  const resultEl = document.getElementById("cough-result");
  coughCount = 0;
  listening = true;
  statusEl.textContent = "Listening... please stay near the microphone.";

  try {
    const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
    const audioCtx = new (window.AudioContext || window.webkitAudioContext)();
    const source = audioCtx.createMediaStreamSource(stream);
    const analyser = audioCtx.createAnalyser();
    analyser.fftSize = 1024;
    source.connect(analyser);

    const data = new Uint8Array(analyser.frequencyBinCount);
    let lastSpikeTime = 0;
    const SPIKE_THRESHOLD = 165;   // amplitude threshold, tune by testing
    const MIN_GAP_MS = 400;        // avoid counting one cough multiple times

    function checkFrame() {
      if (!listening) return;
      analyser.getByteTimeDomainData(data);
      let peak = 0;
      for (let i = 0; i < data.length; i++) {
        const val = Math.abs(data[i] - 128);
        if (val > peak) peak = val;
      }
      const now = Date.now();
      if (peak > SPIKE_THRESHOLD && now - lastSpikeTime > MIN_GAP_MS) {
        coughCount++;
        lastSpikeTime = now;
      }
      requestAnimationFrame(checkFrame);
    }
    checkFrame();

    setTimeout(() => {
      listening = false;
      stream.getTracks().forEach(t => t.stop());
      audioCtx.close();
      statusEl.textContent = "Done listening.";
      resultEl.textContent = `Detected ${coughCount} possible cough/sneeze event(s).`;
      document.getElementById("cough_count_field").value = coughCount;
      document.getElementById("cough-submit").disabled = false;
    }, durationSeconds * 1000);

  } catch (err) {
    statusEl.textContent = "Microphone access was not granted, so this step will be skipped.";
    document.getElementById("cough-submit").disabled = false;
  }
}
