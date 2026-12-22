// Botón "Buscar en ARCA": completa los datos del cliente desde el padrón de ARCA.
// Uso: <button type="button" data-padron="prefijo"> donde los campos se llaman prefijo + nombre
// (razon_social, condicion_iva, tipo_doc, nro_doc, domicilio, localidad). Muestra el resultado en
// el elemento con id "padron-mensaje-" + prefijo.
(function () {
  function campo(form, nombre) { return form.querySelector('[name="' + nombre + '"]'); }

  document.querySelectorAll('[data-padron]').forEach(function (boton) {
    boton.addEventListener('click', function () {
      var p = boton.getAttribute('data-padron') || '';
      var form = boton.form || document;
      var mensaje = document.getElementById('padron-mensaje-' + (p || 'cliente'));
      var cuit = campo(form, p + 'nro_doc').value;
      mensaje.className = 'padron-mensaje';
      mensaje.textContent = 'Buscando en ARCA…';
      boton.disabled = true;
      fetch(boton.getAttribute('data-url') + '?cuit=' + encodeURIComponent(cuit))
        .then(function (r) { return r.json(); })
        .then(function (d) {
          if (d.error) {
            mensaje.className = 'padron-mensaje error';
            mensaje.textContent = d.error;
            return;
          }
          ['razon_social', 'condicion_iva', 'tipo_doc', 'nro_doc', 'domicilio', 'localidad'].forEach(function (n) {
            var c = campo(form, p + n);
            if (c && d[n] !== undefined && (d[n] || n !== 'domicilio' && n !== 'localidad')) {
              c.value = d[n];
              c.dispatchEvent(new Event('change'));
            }
          });
          mensaje.className = 'padron-mensaje ok';
          mensaje.textContent = '✔ Datos traídos de ARCA: ' + d.razon_social + ' (' + d.condicion + '). ' +
            d.avisos.join(' ') + ' Revisalos y completá el email.';
        })
        .catch(function () {
          mensaje.className = 'padron-mensaje error';
          mensaje.textContent = 'No se pudo consultar a ARCA. Revisá la conexión a internet.';
        })
        .finally(function () { boton.disabled = false; });
    });
  });
})();
