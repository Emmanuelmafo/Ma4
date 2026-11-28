(() => {
  const photoInput = document.getElementById('label-photo');
  const readButton = document.getElementById('read-label');
  const nameInput = document.getElementById('product-name');
  const statusText = document.getElementById('ocr-status');
  if (!photoInput || !readButton || !nameInput || !statusText) return;

  let workerPromise;

  async function preparePhoto(file) {
    const bitmap = await createImageBitmap(file);
    const maxSide = 2200;
    const scale = Math.min(2, maxSide / Math.max(bitmap.width, bitmap.height));
    const width = Math.max(1, Math.round(bitmap.width * scale));
    const height = Math.max(1, Math.round(bitmap.height * scale));
    const original = document.createElement('canvas');
    original.width = width;
    original.height = height;
    const ctx = original.getContext('2d', { willReadFrequently: true });
    ctx.imageSmoothingEnabled = true;
    ctx.imageSmoothingQuality = 'high';
    ctx.drawImage(bitmap, 0, 0, width, height);
    bitmap.close();

    // Improve faded print while retaining the original colour image as a fallback.
    const enhanced = document.createElement('canvas');
    enhanced.width = width;
    enhanced.height = height;
    const ectx = enhanced.getContext('2d', { willReadFrequently: true });
    ectx.drawImage(original, 0, 0);
    const frame = ectx.getImageData(0, 0, width, height);
    const px = frame.data;
    let min = 255, max = 0;
    for (let i = 0; i < px.length; i += 4) {
      const y = 0.299 * px[i] + 0.587 * px[i + 1] + 0.114 * px[i + 2];
      min = Math.min(min, y);
      max = Math.max(max, y);
    }
    const range = Math.max(35, max - min);
    for (let i = 0; i < px.length; i += 4) {
      const y = 0.299 * px[i] + 0.587 * px[i + 1] + 0.114 * px[i + 2];
      const v = Math.max(0, Math.min(255, ((y - min) / range) * 255));
      px[i] = px[i + 1] = px[i + 2] = v;
    }
    ectx.putImageData(frame, 0, 0);

    // A central crop can help when the product label occupies the middle of the photo.
    // Keep the full-image passes first so text near the edges is not lost.
    const crop = document.createElement('canvas');
    crop.width = Math.round(width * 0.82);
    crop.height = Math.round(height * 0.82);
    crop.getContext('2d').drawImage(
      enhanced,
      Math.round(width * 0.09), Math.round(height * 0.09),
      crop.width, crop.height,
      0, 0, crop.width, crop.height
    );
    return [original, enhanced, crop];
  }

  async function getWorker() {
    if (!window.Tesseract) {
      throw new Error('OCR engine did not load. Check your internet connection and try again.');
    }
    if (!workerPromise) {
      workerPromise = Tesseract.createWorker('eng', 1);
    }
    return workerPromise;
  }

  readButton.addEventListener('click', async () => {
    const file = photoInput.files && photoInput.files[0];
    if (!file) {
      statusText.textContent = 'Take or select a clear, close-up photo of the printed product name.';
      return;
    }
    if (!file.type.startsWith('image/')) {
      statusText.textContent = 'Please choose an image file.';
      return;
    }
    if (file.size > 12 * 1024 * 1024) {
      statusText.textContent = 'Choose a photo smaller than 12 MB.';
      return;
    }

    readButton.disabled = true;
    nameInput.value = '';
    try {
      statusText.textContent = 'Preparing the actual product photo…';
      const variants = await preparePhoto(file);
      const worker = await getWorker();
      const passes = [
        { image: variants[0], mode: Tesseract.PSM.SPARSE_TEXT, label: 'reading the full photo' },
        { image: variants[1], mode: Tesseract.PSM.SPARSE_TEXT, label: 'enhancing faded label text' },
        { image: variants[2], mode: Tesseract.PSM.SINGLE_BLOCK, label: 'checking the label area' }
      ];
      let best = { text: '', confidence: 0 };

      for (let i = 0; i < passes.length; i++) {
        if (i === 0) statusText.textContent = 'Reading text directly from your photo…';
        else statusText.textContent = 'Checking an improved view (' + (i + 1) + ' of 3)…';

        await worker.setParameters({
          tessedit_pageseg_mode: passes[i].mode,
          preserve_interword_spaces: '1'
        });
        const result = await worker.recognize(passes[i].image);
        const text = (result.data.text || '').replace(/[\t ]+/g, ' ').replace(/\n{3,}/g, '\n\n').trim();
        const confidence = Number(result.data.confidence || 0);
        if (text && confidence > best.confidence) best = { text, confidence };
        if (best.confidence >= 78) break;
      }

      if (!best.text || best.confidence < 45) {
        statusText.textContent = 'The photo is not clear enough for a reliable reading (best confidence ' +
          Math.round(best.confidence) + '%). Move closer, keep the label flat and well-lit, then try again. You can also type the name.';
        return;
      }

      nameInput.value = best.text;
      statusText.textContent = 'Text read from your photo (' + Math.round(best.confidence) +
        '% confidence). Check every word against the label before saving. SmartShop does not invent missing words.';
    } catch (error) {
      statusText.textContent = error.message || 'Could not read this photo. Try again or type the name manually.';
    } finally {
      readButton.disabled = false;
    }
  });
})();