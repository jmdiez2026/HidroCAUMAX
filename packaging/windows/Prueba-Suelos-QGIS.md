# Probar HidroCAUMAX Suelos en QGIS

Esta versión experimental se instala desde el ZIP de esta publicación en el perfil **HidroCAUMAX-Suelos**. El perfil tiene su propia instalación de complementos y sus propios resultados.

1. En QGIS, abre **Configuración → Perfiles de usuario → Nuevo perfil** y escribe **HidroCAUMAX-Suelos**. QGIS abrirá otra ventana con ese perfil.
2. En la nueva ventana, instala y activa el complemento **CAUMAX** que utiliza HidroCAUMAX.
3. Descarga el archivo **HidroCAUMAX_Suelos…zip** y el **SHA256SUMS.txt** de esta publicación. En **Complementos → Administrar e instalar complementos → Instalar a partir de ZIP**, selecciona el ZIP y activa HidroCAUMAX.
4. Abre un proyecto de prueba y revisa las capas de suelo desde la barra de HidroCAUMAX. Para revisar el recorte, abre una cuenca con **IC-5.2 Análisis Cuenca** o con **SNZI-Análisis Cuenca**.
5. Para volver a tu instalación habitual, abre QGIS con tu perfil anterior desde **Configuración → Perfiles de usuario**. Para probar otra revisión de suelos, instala su ZIP en **HidroCAUMAX-Suelos**.

En Windows puedes cotejar el ZIP con **SHA256SUMS.txt** ejecutando `Get-FileHash -Algorithm SHA256` seguido de la ruta del ZIP en PowerShell.
