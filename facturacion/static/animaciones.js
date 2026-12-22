// Animaciones del sistema: números que cuentan, barras que crecen y entrada suave del contenido.
// Si la PC tiene activado "reducir animaciones", se muestra todo directo, sin movimiento.
(function () {
  var quieto = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  var pesos = new Intl.NumberFormat('es-AR', { minimumFractionDigits: 2, maximumFractionDigits: 2 });

  function formato(centavos) {
    var texto = '$ ' + pesos.format(Math.abs(centavos) / 100);
    return centavos < 0 ? '-' + texto : texto;
  }

  // Números de las tarjetas: cuentan desde 0 hasta el valor real (con freno suave al final).
  function contar(el) {
    var final = parseInt(el.getAttribute('data-contar'), 10);
    if (isNaN(final) || final === 0 || quieto) return;
    var duracion = 900, inicio = null;
    function paso(t) {
      if (inicio === null) inicio = t;
      var avance = Math.min((t - inicio) / duracion, 1);
      var suave = 1 - Math.pow(1 - avance, 3);
      el.textContent = formato(Math.round(final * suave));
      if (avance < 1) requestAnimationFrame(paso);
      else el.textContent = formato(final);
    }
    el.textContent = formato(0);
    requestAnimationFrame(paso);
  }

  document.querySelectorAll('[data-contar]').forEach(contar);

  // Entrada escalonada: cada bloque del contenido aparece un poquito después del anterior.
  ['main > *', '.accesos > *', '.tarjetas-inicio > *', '.tareas > li', '.barra-mes'].forEach(function (grupo) {
    document.querySelectorAll(grupo).forEach(function (el, i) {
      el.style.setProperty('--orden', Math.min(i, 10));
    });
  });

  // Después del primer cuadro, se activan las transiciones (barras que crecen, etc.).
  requestAnimationFrame(function () {
    requestAnimationFrame(function () { document.body.classList.add('listo'); });
  });
})();
