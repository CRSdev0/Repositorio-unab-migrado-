const mongoose = require('mongoose');
const Producto = require('./models/producto');

async function migrarStock() {
  const uri = process.env.MONGODB_URI;
  if (!uri) throw new Error('Indique la base a migrar mediante MONGODB_URI.');
  await mongoose.connect(uri, { serverSelectionTimeoutMS: 5000 });
  const res = await Producto.updateMany({ stock: { $exists: false } }, { $set: { stock: 0 } });
  console.log(`Productos sin stock inicializados en cero: ${res.modifiedCount}`);
}

migrarStock()
  .catch(error => { console.error('Falló la migración:', error.message); process.exitCode = 1; })
  .finally(() => mongoose.disconnect());
