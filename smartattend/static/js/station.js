(function () {
  var root = document.querySelector("[data-station]");
  if (!root) return;

  var video = document.getElementById("station-video");
  var cameraBox = document.getElementById("station-camera");
  var cameraState = document.getElementById("camera-state");
  var hint = document.getElementById("station-hint");
  var statusCard = document.getElementById("status-card");
  var statusTitle = document.getElementById("status-title");
  var statusBody = document.getElementById("status-body");
  var log = document.getElementById("scan-log");
  var startBtn = document.getElementById("start-scan");
  var stopBtn = document.getElementById("stop-scan");
  var captureBtn = document.getElementById("capture-scan");
  var retryBtn = document.getElementById("retry-scan");
  var resetBtn = document.getElementById("reset-scan");
  var panel = document.getElementById("new-face-panel");
  var studentSelect = document.getElementById("register-student");
  var registerBtn = document.getElementById("register-face");
  var canvas = document.createElement("canvas");
  var scanUrl = root.dataset.scanUrl;
  var registerUrl = root.dataset.registerUrl;
  var unenrolled = parseInt(root.dataset.unenrolled, 10) || 0;
  var token = document.querySelector('meta[name="csrf-token"]').content;

  var stream = null;
  var timer = null;
  var live = false;
  var busy = false;
  var lastFrame = null;
  var lastLogKey = "";
  var lastLogAt = 0;
  var resumeTimeout = null;

  var titles = {
    present: "Present recorded",
    duplicate: "Already recorded",
    no_face: "No face detected",
    multiple_faces: "Multiple faces",
    unrecognized: "Not recognized",
    ambiguous: "Ambiguous match",
    ineligible: "Not eligible",
    session_closed: "Session closed",
    error: "Error"
  };
  var kinds = {
    present: "present",
    duplicate: "duplicate",
    no_face: "warn",
    multiple_faces: "warn",
    unrecognized: "warn",
    ambiguous: "warn",
    ineligible: "error",
    session_closed: "error",
    error: "error"
  };

  function setStatus(title, body, kind) {
    statusTitle.textContent = title;
    statusBody.textContent = body || "";
    statusCard.className = "statuscard " + (kind || "");
  }

  function addLog(status, message, manual) {
    var now = Date.now();
    var key = status + "|" + message;
    if (!manual && key === lastLogKey && now - lastLogAt < 8000) return;
    lastLogKey = key;
    lastLogAt = now;
    var item = document.createElement("li");
    var time = document.createElement("time");
    time.textContent = new Date().toTimeString().slice(0, 8);
    item.appendChild(time);
    item.appendChild(
      document.createTextNode((titles[status] || status) + " \u2014 " + (message || ""))
    );
    log.insertBefore(item, log.firstChild);
    while (log.children.length > 10) log.removeChild(log.lastChild);
  }

  function setCameraState(text, on) {
    if (!cameraState) return;
    cameraState.textContent = text;
    cameraState.classList.toggle("on", !!on);
    cameraBox.classList.toggle("live", !!on);
  }

  function showPanel() {
    if (unenrolled <= 0) return;
    panel.hidden = false;
    registerBtn.disabled = false;
  }

  function hidePanel() {
    panel.hidden = true;
  }

  function captureFrame() {
    if (!live || video.readyState < 2 || !video.videoWidth) return null;
    var width = Math.min(480, video.videoWidth);
    var height = Math.round((width * video.videoHeight) / video.videoWidth);
    canvas.width = width;
    canvas.height = height;
    canvas.getContext("2d").drawImage(video, 0, 0, width, height);
    return canvas.toDataURL("image/jpeg", 0.85);
  }

  function stopTimer() {
    if (timer) clearInterval(timer);
    timer = null;
  }

  function pauseAuto(ms) {
    stopTimer();
    if (resumeTimeout) clearTimeout(resumeTimeout);
    resumeTimeout = setTimeout(function () {
      if (live && !timer) timer = setInterval(autoTick, 2000);
    }, ms);
  }

  function applyResult(data, manual) {
    var student = data.student ? " (" + data.student.usn + ")" : "";
    var message = (data.message || "") + student;

    if (data.status === "present") {
      setStatus("Present recorded", message, "present");
      hidePanel();
      pauseAuto(4000);
    } else if (data.status === "duplicate") {
      setStatus("Already recorded", message, "duplicate");
      hidePanel();
      pauseAuto(4000);
    } else if (data.status === "unrecognized") {
      if (unenrolled > 0 && data.face_detected) {
        setStatus("New face detected", "Select the student and register this face to mark attendance.", "warn");
        showPanel();
      } else {
        setStatus("Not recognized", "This face is not registered. Mark attendance manually if needed.", "warn");
        hidePanel();
      }
    } else {
      setStatus(titles[data.status] || "Scan result", data.message || "", kinds[data.status]);
      hidePanel();
    }
    addLog(data.status, data.message || "", manual);
  }

  async function scan(frame, manual) {
    if (busy || !frame) return;
    busy = true;
    lastFrame = frame;
    try {
      var response = await fetch(scanUrl, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "X-CSRFToken": token
        },
        body: JSON.stringify({ image: frame })
      });
      var data = await response.json();
      applyResult(data, manual);
    } catch (err) {
      setStatus("Connection problem", "Could not reach the server. Check the network and try again.", "error");
    } finally {
      busy = false;
    }
  }

  function autoTick() {
    if (!live || busy) return;
    var frame = captureFrame();
    if (frame) scan(frame, false);
  }

  async function start() {
    if (live) return;
    hidePanel();
    try {
      stream = await navigator.mediaDevices.getUserMedia({
        video: { width: 640, height: 480, facingMode: "user" },
        audio: false
      });
      video.srcObject = stream;
      await video.play();
      live = true;
      hint.style.display = "none";
      setCameraState("Live", true);
      startBtn.disabled = true;
      stopBtn.disabled = false;
      captureBtn.disabled = false;
      retryBtn.disabled = false;
      setStatus("Scanning", "Student should look straight at the camera. Attendance is recorded automatically.", "warn");
      timer = setInterval(autoTick, 2000);
    } catch (err) {
      live = false;
      setCameraState("Off", false);
      setStatus("Camera unavailable", err.message + " \u2014 check the browser camera permission and try Reset.", "error");
    }
  }

  function stop() {
    stopTimer();
    if (resumeTimeout) clearTimeout(resumeTimeout);
    if (stream) stream.getTracks().forEach(function (track) { track.stop(); });
    stream = null;
    live = false;
    video.srcObject = null;
    hint.style.display = "";
    setCameraState("Off", false);
    startBtn.disabled = false;
    stopBtn.disabled = true;
    captureBtn.disabled = true;
    retryBtn.disabled = !lastFrame;
    hidePanel();
    setStatus("Camera stopped", "Press Start camera to resume scanning.", "warn");
  }

  async function reset() {
    stopTimer();
    if (resumeTimeout) clearTimeout(resumeTimeout);
    log.innerHTML = "";
    hidePanel();
    lastFrame = null;
    lastLogKey = "";
    setStatus("Resetting", "Reconnecting the camera\u2026", "warn");
    if (live) {
      stop();
    }
    await start();
  }

  startBtn.addEventListener("click", start);
  stopBtn.addEventListener("click", stop);
  captureBtn.addEventListener("click", function () {
    var frame = captureFrame();
    if (!frame) {
      setStatus("Camera not ready", "Wait for the camera preview, then capture again.", "warn");
      return;
    }
    scan(frame, true);
  });
  retryBtn.addEventListener("click", function () {
    var frame = lastFrame || captureFrame();
    if (!frame) {
      setStatus("Nothing to retry", "Start the camera and capture a face first.", "warn");
      return;
    }
    scan(frame, true);
  });
  resetBtn.addEventListener("click", reset);

  registerBtn.addEventListener("click", async function () {
    if (!lastFrame) {
      setStatus("No capture", "Capture the student's face before registering.", "warn");
      return;
    }
    var studentId = studentSelect.value;
    if (!studentId) {
      setStatus("Select a student", "Choose the student this face belongs to.", "warn");
      return;
    }
    registerBtn.disabled = true;
    registerBtn.textContent = "Registering\u2026";
    try {
      var response = await fetch(registerUrl, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "X-CSRFToken": token
        },
        body: JSON.stringify({ image: lastFrame, student_id: Number(studentId) })
      });
      var data = await response.json();
      if (!response.ok || !data.ok) {
        setStatus("Registration failed", data.message || "Could not register this face.", "error");
        registerBtn.disabled = false;
        registerBtn.textContent = "Register face & mark present";
        return;
      }
      var chosen = studentSelect.options[studentSelect.selectedIndex];
      if (chosen) chosen.remove();
      unenrolled = Math.max(unenrolled - 1, 0);
      hidePanel();
      setStatus("Face registered", data.message, "present");
      addLog(data.status || "present", data.message || "", true);
      registerBtn.textContent = "Register face & mark present";
      pauseAuto(4000);
    } catch (err) {
      setStatus("Registration failed", "Network error while saving the face. Try again.", "error");
      registerBtn.disabled = false;
      registerBtn.textContent = "Register face & mark present";
    }
  });

  window.addEventListener("pagehide", function () {
    stopTimer();
    if (stream) stream.getTracks().forEach(function (track) { track.stop(); });
  });
})();
