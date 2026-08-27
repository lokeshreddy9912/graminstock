// Product photo capture: lets a shopkeeper take a photo with the device
// camera, pick one from the gallery, or fall back to the OS camera app when
// getUserMedia isn't available. Shared by add_product.html and
// edit_product.html, which use identical element ids for this widget.
(function () {
    var cameraInput = document.getElementById('cameraInput');
    var galleryInput = document.getElementById('galleryInput');
    var photoInput = document.getElementById('photo');
    var previewWrap = document.getElementById('photoPreviewWrap');
    var previewImg = document.getElementById('photoPreviewImg');

    var cameraModal = document.getElementById('cameraModal');
    var cameraVideo = document.getElementById('cameraVideo');
    var cameraCanvas = document.getElementById('cameraCanvas');
    var cameraFlash = document.getElementById('cameraFlash');
    var cameraStream = null;
    var facingMode = 'environment';
    // Bumped on every startCamera() call so that if two
    // getUserMedia() requests end up racing (e.g. "Flip"
    // tapped again before the first camera finished opening),
    // the loser's stream gets stopped instead of leaking.
    var cameraRequestId = 0;

    function setPhotoFile(file) {
        var dataTransfer = new DataTransfer();
        dataTransfer.items.add(file);
        photoInput.files = dataTransfer.files;

        var reader = new FileReader();
        reader.onload = function (e) {
            previewImg.src = e.target.result;
            previewWrap.classList.add('has-photo');
        };
        reader.readAsDataURL(file);
    }

    function useFile(sourceInput) {
        var file = sourceInput.files && sourceInput.files[0];
        if (!file) return;
        setPhotoFile(file);
    }

    document.getElementById('removePhotoBtn').addEventListener('click', function () {
        photoInput.value = '';
        cameraInput.value = '';
        galleryInput.value = '';
        previewWrap.classList.remove('has-photo');
        previewImg.src = '';
    });

    document.getElementById('chooseGalleryBtn').addEventListener('click', function () {
        galleryInput.click();
    });

    cameraInput.addEventListener('change', function () { useFile(cameraInput); });
    galleryInput.addEventListener('change', function () { useFile(galleryInput); });

    function stopCamera() {
        // Invalidate any getUserMedia() request still in flight -- otherwise
        // tapping Cancel before the permission prompt resolves closes the
        // modal here with nothing to stop yet, and the stream that arrives
        // moments later gets attached anyway (camera keeps running behind
        // a closed modal). Same guard startCamera() already relies on for
        // the "Flip camera" race.
        cameraRequestId++;

        if (cameraStream) {
            cameraStream.getTracks().forEach(function (track) { track.stop(); });
            cameraStream = null;
        }
        cameraVideo.srcObject = null;
        cameraModal.classList.remove('open');
    }

    function startCamera() {
        if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
            // No live camera support in this browser: fall back to the OS camera app.
            cameraInput.click();
            return;
        }

        cameraModal.classList.add('open');

        if (cameraStream) {
            cameraStream.getTracks().forEach(function (track) { track.stop(); });
            cameraStream = null;
        }

        var requestId = ++cameraRequestId;

        navigator.mediaDevices.getUserMedia({
            video: { facingMode: { ideal: facingMode } },
            audio: false
        }).then(function (stream) {
            if (requestId !== cameraRequestId) {
                // A newer startCamera() call already won --
                // release this now-unwanted stream instead of
                // leaking it.
                stream.getTracks().forEach(function (track) { track.stop(); });
                return;
            }
            cameraStream = stream;
            cameraVideo.srcObject = stream;
        }).catch(function () {
            // Camera permission denied or unavailable: fall back to the OS camera app.
            stopCamera();
            cameraInput.click();
        });
    }

    document.getElementById('takePhotoBtn').addEventListener('click', startCamera);
    document.getElementById('cameraCancelBtn').addEventListener('click', stopCamera);

    document.getElementById('cameraSwitchBtn').addEventListener('click', function () {
        facingMode = (facingMode === 'environment') ? 'user' : 'environment';
        startCamera();
    });

    document.getElementById('cameraShutterBtn').addEventListener('click', function () {
        if (!cameraStream) return;

        var width = cameraVideo.videoWidth;
        var height = cameraVideo.videoHeight;
        cameraCanvas.width = width;
        cameraCanvas.height = height;
        cameraCanvas.getContext('2d').drawImage(cameraVideo, 0, 0, width, height);

        cameraFlash.classList.remove('flash');
        void cameraFlash.offsetWidth; // restart the flash animation
        cameraFlash.classList.add('flash');

        cameraCanvas.toBlob(function (blob) {
            if (!blob) return;
            var file = new File([blob], 'product-photo.jpg', { type: 'image/jpeg' });
            setPhotoFile(file);
            stopCamera();
        }, 'image/jpeg', 0.9);
    });
})();
