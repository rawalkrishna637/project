(function () {
  var root = document.querySelector("[data-enroll]");
  if (!root) return;

  var video = document.getElementById("enroll-video");
  var hint = document.getElementById("camera-hint");
  var thumbs = document.getElementById("thumbs");
  var message = document.getElementById("enroll-message");
  var submitBtn = document.getElementById("submit-enroll");
  var captureBtn = document.getElementById("capture");
  var startBtn = document.getElementById("start-camera");
  var upload = document.getElementById("upload");
  var canvas = document.createElement("canvas");
  var limit = parseInt(root.dataset.limit, 10) || 5;
  var existing = parseInt(root.dataset.existing, 10) || 0;
  var capacity = Math.max(limit - existing, 0);
  var shots = [];
  var stream = null;

  function say(text, kind) {
    message.textContent = text;
    message.className = "flash " + (kind || "info");
  }

  function refresh() {
    thumbs.innerHTML = "";
    shots.forEach(function (src, index) {
      var box = document.createElement("div");
      box.className = "thumb";
      var img = document.createElement("img");
      img.src = src;
      img.alt = "Sample " + (index + 1);
      var remove = document.createElement("button");
      remove.type = "button";
      remove.textContent = "\u00d7";
      remove.addEventListener("click", function () {
        shots.splice(index, 1);
        refresh();
      });
      box.appendChild(img);
      box.appendChild(remove);
      thumbs.appendChild(box);
    });
    submitBtn.disabled = shots.length === 0;
    captureBtn.disabled = !stream || shots.length >= capacity;
    if (shots.length >= capacity) {
      say("Sample limit reached (" + capacity + "). Save or remove a sample to continue.", "info");
    }
  }

  startBtn.addEventListener("click", async function () {
    try {
      stream = await navigator.mediaDevices.getUserMedia({
        video: { width: 640, height: 480, facingMode: "user" },
        audio: false
      });
      video.srcObject = stream;
      await video.play();
      hint.style.display = "none";
      captureBtn.disabled = shots.length >= capacity;
      say("Camera ready. Capture 3\u20135 samples at slightly different angles.");
    } catch (err) {
      say("Camera unavailable: " + err.message + ". You can upload photos instead.", "error");
    }
  });

  captureBtn.addEventListener("click", function () {
    if (!stream || video.readyState < 2) return;
    var width = Math.min(480, video.videoWidth);
    var height = Math.round((width * video.videoHeight) / video.videoWidth);
    canvas.width = width;
    canvas.height = height;
    canvas.getContext("2d").drawImage(video, 0, 0, width, height);
    shots.push(canvas.toDataURL("image/jpeg", 0.9));
    refresh();
    if (shots.length < capacity) {
      say(shots.length + " sample(s) ready. Capture a different angle or save.", "info");
    }
  });

  upload.addEventListener("change", function () {
    Array.prototype.slice.call(upload.files).forEach(function (file) {
      if (shots.length >= capacity) return;
      var reader = new FileReader();
      reader.onload = function (event) {
        shots.push(event.target.result);
        refresh();
      };
      reader.readAsDataURL(file);
    });
    upload.value = "";
  });

  submitBtn.addEventListener("click", async function () {
    submitBtn.disabled = true;
    say("Saving samples\u2026");
    var token = document.querySelector('meta[name="csrf-token"]').content;
    try {
      var response = await fetch(root.dataset.action, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "X-CSRFToken": token
        },
        body: JSON.stringify({ images: shots })
      });
      var data = await response.json();
      if (!response.ok || !data.ok) {
        say(data.message || "Enrollment failed.", "error");
        submitBtn.disabled = false;
        return;
      }
      var text = data.message;
      if (data.rejected) text += " " + data.rejected + " sample(s) rejected.";
      say(text, "success");
      setTimeout(function () { location.reload(); }, 900);
    } catch (err) {
      say("Network error while saving samples. Is the server running?", "error");
      submitBtn.disabled = false;
    }
  });

  window.addEventListener("pagehide", function () {
    if (stream) stream.getTracks().forEach(function (track) { track.stop(); });
  });

  refresh();
})();
