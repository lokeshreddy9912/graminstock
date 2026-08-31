// Product photo capture: three ways to get a photo into the form's one
// `name="photo"` file input --
//   1. A live in-page camera (getUserMedia + a <video> preview + a
//      shutter button that snapshots the current frame onto a <canvas>
//      and turns it into a File) -- the primary path on devices/browsers
//      that support it, since it shows exactly what's about to be
//      captured before committing to it.
//   2. A plain <input type="file" accept="image/*" capture="environment">
//      fallback for anything without live camera support (or where
//      getUserMedia is denied/unavailable/errors) -- opens the OS camera
//      app directly instead of a live in-page preview.
//   3. A plain gallery <input type="file" accept="image/*"> (no
//      capture attribute) for picking an existing photo.
//
// Whichever path produces a file, it's copied into the one real
// `name="photo"` input via the DataTransfer API and a preview thumbnail
// is shown, so the rest of the form (and the server) only ever sees one
// submitted photo regardless of which path was used.
function initProductPhotoCamera() {
    var photoInput = document.getElementById('photo');
    var takePhotoBtn = document.getElementById('takePhotoBtn');
    var chooseGalleryBtn = document.getElementById('chooseGalleryBtn');
    var galleryInput = document.getElementById('galleryInput');
    var cameraInput = document.getElementById('cameraInput');
    var previewWrap = document.getElementById('photoPreviewWrap');
    var previewImg = document.getElementById('photoPreviewImg');
    var removeBtn = document.getElementById('removePhotoBtn');
    // Only present on the edit page (there's nothing to "revert to" on
    // add, since there's no existing shop/catalogue photo yet).
    var removeCustomPhotoFlag = document.getElementById('removeCustomPhotoFlag');

    var cameraModal = document.getElementById('cameraModal');
    var cameraVideo = document.getElementById('cameraVideo');
    var cameraCanvas = document.getElementById('cameraCanvas');
    var cameraFlash = document.getElementById('cameraFlash');
    var cameraCancelBtn = document.getElementById('cameraCancelBtn');
    var cameraShutterBtn = document.getElementById('cameraShutterBtn');
    var cameraSwitchBtn = document.getElementById('cameraSwitchBtn');

    if (!photoInput) {
        return;
    }

    var stream = null;
    var facingMode = 'environment';

    function setPhotoFile(file) {
        var dt = new DataTransfer();
        dt.items.add(file);
        photoInput.files = dt.files;

        var reader = new FileReader();
        reader.onload = function () {
            previewImg.src = reader.result;
            previewWrap.classList.add('has-photo');
        };
        reader.readAsDataURL(file);
    }

    function stopStream() {
        if (stream) {
            stream.getTracks().forEach(function (track) { track.stop(); });
            stream = null;
        }
    }

    function closeCameraModal() {
        stopStream();
        cameraModal.classList.remove('open');
    }

    function startStream() {
        return navigator.mediaDevices.getUserMedia({ video: { facingMode: facingMode } })
            .then(function (mediaStream) {
                stream = mediaStream;
                cameraVideo.srcObject = stream;
            });
    }

    function openCameraModal() {
        if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
            // No live-camera support at all (older browser, insecure
            // origin, etc.) -- fall back to the OS camera app via the
            // hidden capture-attribute input rather than showing a
            // modal that can never actually start.
            cameraInput.click();
            return;
        }
        cameraModal.classList.add('open');
        startStream().catch(function () {
            // Permission denied, camera busy, no camera device, etc. --
            // same OS-camera-app fallback as no getUserMedia at all,
            // rather than leaving a dead, stream-less modal open.
            closeCameraModal();
            cameraInput.click();
        });
    }

    takePhotoBtn.addEventListener('click', openCameraModal);
    chooseGalleryBtn.addEventListener('click', function () {
        galleryInput.click();
    });
    cameraCancelBtn.addEventListener('click', closeCameraModal);

    cameraSwitchBtn.addEventListener('click', function () {
        var previousFacingMode = facingMode;
        facingMode = facingMode === 'environment' ? 'user' : 'environment';
        stopStream();
        startStream().catch(function () {
            // Couldn't switch (e.g. this device has no front camera) --
            // stay on whichever side was already working rather than
            // leaving the preview frozen on the failed attempt.
            facingMode = previousFacingMode;
            startStream().catch(closeCameraModal);
        });
    });

    cameraShutterBtn.addEventListener('click', function () {
        cameraCanvas.width = cameraVideo.videoWidth;
        cameraCanvas.height = cameraVideo.videoHeight;
        cameraCanvas.getContext('2d').drawImage(cameraVideo, 0, 0);

        cameraFlash.classList.add('flash');
        setTimeout(function () { cameraFlash.classList.remove('flash'); }, 250);

        cameraCanvas.toBlob(function (blob) {
            if (!blob) {
                return;
            }
            setPhotoFile(new File([blob], 'camera-photo.jpg', { type: 'image/jpeg' }));
            closeCameraModal();
        }, 'image/jpeg', 0.9);
    });

    cameraInput.addEventListener('change', function () {
        if (cameraInput.files.length) {
            setPhotoFile(cameraInput.files[0]);
        }
    });
    galleryInput.addEventListener('change', function () {
        if (galleryInput.files.length) {
            setPhotoFile(galleryInput.files[0]);
        }
    });

    removeBtn.addEventListener('click', function () {
        photoInput.value = '';
        previewImg.src = '';
        previewWrap.classList.remove('has-photo');
        // Tapping Remove always means "no photo for this listing" --
        // whether that was a photo just taken/chosen and not yet saved,
        // or the existing shop-specific photo -- so it also asks the
        // server to fall back to the catalogue photo, the same one
        // control doing both jobs rather than a separate checkbox for
        // the second one.
        if (removeCustomPhotoFlag) {
            removeCustomPhotoFlag.value = 'yes';
        }
    });
}
