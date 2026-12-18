document.addEventListener('DOMContentLoaded', () => {
    const audience = document.getElementById('id_audience');
    if (audience) {
        const update = () => {
            [['classrooms', 'students'], ['teachers', 'teachers']].forEach(([name, value]) => {
                const field = document.querySelector(`[data-field="${name}"]`);
                if (!field) return;
                field.hidden = audience.value !== value;
                field.querySelectorAll('input').forEach(input => { input.disabled = field.hidden; });
            });
        };
        audience.addEventListener('change', update);
        update();
    }
    const kind = document.getElementById('id_content_type');
    const upload = document.getElementById('id_file');
    const videoExtensions = /\.(mp4|webm|mov|m4v|avi|mkv|3gp)$/i;
    const validate = input => {
        if (input.name === 'feedback_file') return; // handled by teacher-feedback.js
        const videoMode = kind && upload && input.form === upload.form && input.name === upload.name && kind.value === 'video';
        const tooLarge = Array.from(input.files).some(file =>
            (input.name === 'video' || videoMode || videoExtensions.test(file.name) || file.type.startsWith('video/'))
            && file.size > 20 * 1024 * 1024
        );
        input.setCustomValidity(tooLarge ? 'حجم هر فیلم نباید بیشتر از ۲۰ مگابایت باشد.' : '');
    };
    if (kind && upload) {
        const update = () => {
            Array.from(upload.form.elements).filter(input => input.type === 'file' && input.name === upload.name).forEach(input => {
                input.accept = kind.value === 'image' ? 'image/*' : kind.value === 'video' ? '.mp4,.webm,.mov,.m4v,.avi,.mkv,.3gp' : '';
                validate(input);
            });
        };
        kind.addEventListener('change', update);
        update();
    }
    document.addEventListener('change', event => {
        const input = event.target;
        if (input.matches('input[type="file"]') && input.name !== 'feedback_file') {
            validate(input);
            input.reportValidity();
        }
    });
});
