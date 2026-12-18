const assert = require('node:assert/strict');
const path = require('node:path');
const { chromium } = require('playwright');

const scripts = ['multiple-uploads.js', 'content-forms.js', 'teacher-feedback.js'];
const pdf = name => ({name, mimeType: 'application/pdf', buffer: Buffer.from('%PDF-1.4\n')});
const png = name => ({name, mimeType: 'image/png', buffer: Buffer.from('image bytes')});

(async () => {
    const browser = await chromium.launch({
        executablePath: process.env.CHROMIUM_PATH || undefined,
        headless: true,
        args: ['--no-sandbox']
    });
    try {
        const page = await browser.newPage();
        await page.setContent(`<form id="material" enctype="multipart/form-data">
          <select id="id_content_type"><option value="image">Image</option><option value="file" selected>File</option><option value="video">Video</option></select>
          <input id="id_file" name="file" type="file" multiple required data-multiple-uploads="1">
          <button type="submit">Send</button>
        </form>
        <form id="feedback" enctype="multipart/form-data">
          <select id="id_feedback_type"><option value="text">Text</option><option value="file" selected>File</option><option value="image">Image</option></select>
          <div data-feedback-upload><input id="id_feedback_file" name="feedback_file" type="file" multiple data-multiple-uploads="1"></div>
        </form>`);
        // The real template scripts execute before DOMContentLoaded. Simulate
        // that lifecycle on this otherwise static browser fixture.
        for (const script of scripts) {
            await page.addScriptTag({path: path.join(__dirname, '../static/js', script)});
        }
        await page.evaluate(() => document.dispatchEvent(new Event('DOMContentLoaded')));
        const material = page.locator('#material');
        const feedback = page.locator('#feedback');
        const filenames = (form, field) => form.evaluate((node, field) =>
            new FormData(node).getAll(field).filter(item => item.name).map(file => file.name), field);
        const addFiles = async (form, files) => {
            const chooser = page.waitForEvent('filechooser');
            await form.getByRole('button', {name: 'افزودن فایل دیگر'}).click();
            await (await chooser).setFiles(files);
        };
        // One batch of PDFs; then separate native selections that preserve it.
        await material.locator('#id_file').setInputFiles([pdf('one.pdf'), pdf('two.pdf')]);
        assert.deepEqual(await filenames(material, 'file'), ['one.pdf', 'two.pdf']);
        await addFiles(material, [pdf('three.pdf')]);
        await addFiles(material, [png('four.png'), png('five.png')]);
        assert.deepEqual(await filenames(material, 'file'), ['one.pdf', 'two.pdf', 'three.pdf', 'four.png', 'five.png']);
        assert.equal(await material.locator('input[type=file]').count(), 3);
        assert.equal(await material.locator('input[type=file]').last().getAttribute('multiple'), '');
        // Remove one native batch, without disturbing another.
        await material.getByRole('button', {name: 'حذف این انتخاب'}).first().click();
        assert.deepEqual(await filenames(material, 'file'), ['one.pdf', 'two.pdf', 'four.png', 'five.png']);
        await material.getByRole('button', {name: 'پاک‌کردن انتخاب اول'}).click();
        assert.deepEqual(await filenames(material, 'file'), ['four.png', 'five.png']);
        assert.equal(await material.evaluate(form => form.checkValidity()), true);
        await material.getByRole('button', {name: 'حذف این انتخاب'}).click();
        assert.equal(await material.evaluate(form => form.checkValidity()), false);
        // Keep accept filters synchronized after rows have been added.
        await addFiles(material, [pdf('six.pdf')]);
        await material.locator('#id_content_type').selectOption('image');
        assert.deepEqual(await material.locator('input[type=file]').evaluateAll(nodes => nodes.map(n => n.accept)), ['image/*', 'image/*']);
        await material.locator('#id_content_type').selectOption('file');
        assert.deepEqual(await material.locator('input[type=file]').evaluateAll(nodes => nodes.map(n => n.accept)), ['', '']);
        // Validate an oversized video in the second position, not just the first.
        await material.locator('#id_file').setInputFiles([pdf('seven.pdf'),
            {name: 'oversize.mp4', mimeType: 'video/mp4', buffer: Buffer.alloc(20 * 1024 * 1024 + 1)}]);
        assert.equal(await material.locator('#id_file').evaluate(n => n.checkValidity()), false);
        await material.locator('#id_file').setInputFiles([pdf('seven.pdf'), pdf('eight.pdf')]);
        assert.equal(await material.locator('#id_file').evaluate(n => n.checkValidity()), true);
        // File mode allows mixed media; text mode disables all file controls.
        await feedback.locator('#id_feedback_file').setInputFiles([pdf('first.pdf')]);
        await addFiles(feedback, [png('reply.png'), pdf('second.pdf')]);
        assert.deepEqual(await filenames(feedback, 'feedback_file'), ['first.pdf', 'reply.png', 'second.pdf']);
        await feedback.locator('#id_feedback_type').selectOption('text');
        assert.deepEqual(await filenames(feedback, 'feedback_file'), []);
        await feedback.locator('#id_feedback_type').selectOption('file');
        assert.deepEqual(await filenames(feedback, 'feedback_file'), ['first.pdf', 'reply.png', 'second.pdf']);
        console.log('PASS: native multi-PDF, repeated selections, mixed files, removal, required fields, type switches, video limit, and feedback');
    } finally {
        await browser.close();
    }
})().catch(error => { console.error(error); process.exitCode = 1; });
