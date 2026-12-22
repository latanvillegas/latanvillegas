# Mantenimiento del perfil

- El validador offline usa exclusivamente la biblioteca estándar de Python.
- Utilizar anclas HTML explícitas `<a name="..."></a>`, según la documentación de GitHub; no depender de IDs manuales de encabezados.
- Los SVG `assets/projects/openradio.svg` y `assets/projects/futo-themes.svg` se conservan como ilustraciones alternativas históricas, no se descargan al mostrar el README.
- Los diseños conceptuales de Radio Satelital y Biblia Viva conservan su fondo original.
- Las capturas externas están limitadas a rutas autorizadas y commits completos; los badges de Shields conservan su identidad gráfica. No se certifica disponibilidad remota con la validación offline.
- La única animación permitida es el destello de identidad visual de un ciclo, desactivado con movimiento reducido. Los demás SVG son estáticos.
- Comprobar enlaces externos bajo demanda antes de integrar cambios de portafolio (sin workflow periódico).
- Ejecutar `python3 scripts/check_profile.py` y `python3 -m unittest discover -s tests -v` antes de integrar.
