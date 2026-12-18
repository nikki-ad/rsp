document.addEventListener('DOMContentLoaded', () => {
    const kind = document.getElementById('id_feedback_type');
    const group = document.querySelector('[data-feedback-upload]');
    const file = document.getElementById('id_feedback_file');
    if (!kind || !group || !file) return;
    const validate = input => {
        const tooLarge = Array.from(input.files).some(upload =>
            (kind.value === 'video' || /\.(mp4|webm|mov|m4v|avi|mkv|3gp)$/i.test(upload.name) || upload.type.startsWith('video/'))
            && upload.size > 20 * 1024 * 1024
        );
        input.setCustomValidity(tooLarge ? 'حجم هر فیلم نباید بیشتر از ۲۰ مگابایت باشد.' : '');
    };
    const update = () => {
        group.hidden = kind.value === 'text';
        group.querySelectorAll('input, button').forEach(input => { input.disabled = group.hidden; });
        group.querySelectorAll('input[type="file"]').forEach(input => {
            input.accept = kind.value === 'image' ? 'image/*' : kind.value === 'video' ? '.mp4,.webm,.mov,.m4v,.avi,.mkv,.3gp' : '';
            validate(input);
        });
    };
    kind.addEventListener('change', update);
    group.addEventListener('change', event => {
        if (event.target.matches('input[type="file"]')) {
            validate(event.target);
            event.target.reportValidity();
        }
    });
    update();
});
