// Show or hide a password. The button stays hidden when scripts do not run.
document.querySelectorAll('.sfl-password').forEach(function (box) {
  var input = box.querySelector('input');
  var button = box.querySelector('button');
  var name = button.getAttribute('data-name');
  button.hidden = false;
  button.addEventListener('click', function () {
    var show = input.type === 'password';
    input.type = show ? 'text' : 'password';
    button.textContent = show ? 'Hide' : 'Show';
    button.setAttribute('aria-label', (show ? 'Hide ' : 'Show ') + name);
  });
});
