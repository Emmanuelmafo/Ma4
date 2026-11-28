(() => {
  const photoInput = document.getElementById('label-photo');
  const readButton = document.getElementById('read-label');
  const nameInput = document.getElementById('product-name');
  const statusText = document.getElementById('ocr-status');
  if (!photoInput || !readButton || !nameInput || !statusText) return;

  let workerPromise;

  function makeVariants(file) {
    return createImageBitmap(file).then(bitmap => {
      const longestSide = Math.max(bitmap.width, bitmap.height);
      const scale = longestSide > 1600 ? 1600 / longestSide : (longestSide < 900 ? 1.5 : 1);
      const width = Math.round(bitmap.width * scale);
      const height = Math.round(bitmap.height * scale);
      const source = document.createElement('canvas');
      source.width = width;
      source.height = height;
      const sourceContext = source.getContext('2d', { willReadFrequently: true });
      sourceContext.imageSmoothingEnabled = true;
      sourceContext.imageSmoothingQuality = 'high';
      sourceContext.drawImage(bitmap, 0, 0, width, height);
      bitmap.close();

      const original = source;
      const gray = document.createElement('canvas');
      gray.width = width;
      gray.height = height;
      const grayContext = gray.getContext('2d', { willReadFrequently: true });
      grayContext.drawImage(original, 0, 0);
      const imageData = grayContext.getImageData(0, 0, width, height);
      const pixels = imageData.data;
      let min = 255, max = 0;
      for (let i = 0; i < pixels.length; i += 4) {
        const value = Math.round(0.299 * pixels[i] + 0.587 * pixels[i + 1] + 0.114 * pixels[i + 2]);
        pixels[i] = pixels[i + 1] = pixels[i + 2] = value;
        min = Math.min(min, value);
        max = Math.max(max, value);
      }
      const range = Math.max(1, max - min);
      for (let i = 0; i < pixels.length; i += 4) {
        const value = Math.max(0, Math.min(255, ((pixels[i] - min) / range - 0.5) * 1.65 * 255 + 127.5));
        pixels[i] = pixels[i + 1] = pixels[i + 2] = value;
      }
      grayContext.putImageData(imageData, 0, 0);

      return [original, gray];
    });
  }

  async function getWorker() {
    if (!window.Tesseract) throw new Error('Tesseract could not load. Check your internet connection and try again.');
    if (!workerPromise) workerPromise = Tesseract.createWorker('eng', 1);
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
      statusText.textContent = 'Preparing clearer photo versions…';
      const variants = await makeVariants(file);
      const worker = await getWorker();
      statusText.textContent = 'Reading the original photo…';
      await worker.setParameters({ tessedit_pageseg_mode: Tesseract.PSM.SPARSE_TEXT });
      const first = await worker.recognize(variants[0]);
      let best = {
        text: (first.data.text || '').trim(),
        confidence: Number(first.data.confidence || 0)
      };

      // Only run a second pass when the first result is weak.
      // This avoids nine full OCR passes on slower phones.
      if (!best.text || best.confidence < 65) {
        statusText.textContent = 'Improving a weak reading…';
        await worker.setParameters({ tessedit_pageseg_mode: Tesseract.PSM.SINGLE_BLOCK });
        const second = await worker.recognize(variants[1]);
        const candidate = {
          text: (second.data.text || '').trim(),
          confidence: Number(second.data.confidence || 0)
        };
        if (candidate.text && candidate.confidence > best.confidence) best = candidate;
      }

      if (!best.text) {
        statusText.textContent = 'No readable text was detected. Retake a closer, sharper photo or type the name manually.';
        return;
      }
      nameInput.value = best.text;
      statusText.textContent = 'Tesseract detected this text (confidence ' + Math.round(best.confidence) + '%). Check and correct it before saving. OCR may still make mistakes.';
    } catch (error) {
      statusText.textContent = error.message || 'Could not read this photo. Try again or type the name manually.';
    } finally {
      readButton.disabled = false;
    }
  });
})();