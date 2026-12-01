const toggle = document.querySelector('#menu-toggle');
if (toggle) toggle.addEventListener('click', () => {
  const open = document.body.classList.toggle('navigation-open');
  toggle.setAttribute('aria-expanded', String(open));
});
document.querySelectorAll('form').forEach(form => {
  form.addEventListener('submit', () => {
    const button = form.querySelector('[data-busy]');
    if (button) {
      button.disabled = true;
      button.textContent = button.dataset.busy;
    }
  });
});
