#!/usr/bin/env node
/*
 * Seeder database CVM Digital.
 *
 * Mengisi proyek Firebase dengan akun uji dan data contoh untuk setiap fitur:
 * pengguna + PIN chat, jendela absensi, riwayat absensi, cuti/izin,
 * permintaan material, kalender, chat, dan profil perusahaan.
 *
 * Pemakaian (dari folder tools/seed):
 *   npm install
 *   node seed.js --key ./serviceAccountKey.json           # isi data
 *   node seed.js --key ./serviceAccountKey.json --clean   # hapus data seed
 *
 * Aman dijalankan berulang: ID dokumen tetap (awalan "seed-"), jadi menjalankan
 * ulang hanya memperbarui data yang sama, bukan menggandakannya.
 * File serviceAccountKey.json JANGAN di-commit.
 */
const fs = require('fs');
const path = require('path');
const admin = require('firebase-admin');

// ---------- argumen ----------
const args = process.argv.slice(2);
const argVal = (name) => {
  const i = args.indexOf(name);
  return i >= 0 ? args[i + 1] : undefined;
};
const CLEAN = args.includes('--clean');
const keyPath = argVal('--key') || process.env.GOOGLE_APPLICATION_CREDENTIALS;
const PASSWORD = argVal('--password') || 'CvmDemo123!';

if (!keyPath || !fs.existsSync(keyPath)) {
  console.error('Berkas kunci service account tidak ditemukan.');
  console.error('Pakai: node seed.js --key ./serviceAccountKey.json');
  process.exit(1);
}
const key = JSON.parse(fs.readFileSync(path.resolve(keyPath), 'utf8'));
if (key.project_id === 'demo-cvm') {
  console.error('Menolak menjalankan seeder ke proyek dummy demo-cvm.');
  process.exit(1);
}
admin.initializeApp({ credential: admin.credential.cert(key), projectId: key.project_id });
const db = admin.firestore();
const auth = admin.auth();
const { Timestamp, FieldValue } = admin.firestore;

// ---------- waktu (Asia/Makassar, UTC+8) ----------
const TZ = '+08:00';
const pad = (n) => String(n).padStart(2, '0');
function makassarDate(offsetDays = 0) {
  const now = new Date(Date.now() + 8 * 3600 * 1000); // geser ke WITA
  now.setUTCDate(now.getUTCDate() + offsetDays);
  return `${now.getUTCFullYear()}-${pad(now.getUTCMonth() + 1)}-${pad(now.getUTCDate())}`;
}
const at = (dateId, hhmm) => new Date(`${dateId}T${hhmm}:00${TZ}`);
const ts = (d) => Timestamp.fromDate(d);
const isSunday = (dateId) => new Date(`${dateId}T12:00:00${TZ}`).getUTCDay() === 0;

// ---------- akun uji ----------
const ALL_ROLES = {
  superAdmin: true, admin: true, attendance: true, requests: true, calendar: true,
  documents: true, material: true, users: true, companyProfile: true,
};
const PEOPLE = [
  { key: 'admin', email: 'admin@cvm.test', name: 'Admin CVM', division: 'Head Officer', pin: 'CV100001M', roles: ALL_ROLES },
  { key: 'budi', email: 'budi@cvm.test', name: 'Budi Santoso', division: 'Project Officer', pin: 'CV100002M' },
  { key: 'sari', email: 'sari@cvm.test', name: 'Sari Wulandari', division: 'Finance', pin: 'CV100003M' },
  { key: 'andi', email: 'andi@cvm.test', name: 'Andi Pratama', division: 'Purchasing and Logistik', pin: 'CV100004M' },
  { key: 'rina', email: 'rina@cvm.test', name: 'Rina Kartika', division: 'Administrations', pin: 'CV100005M' },
];

async function ensureUser(p) {
  let user;
  try {
    user = await auth.getUserByEmail(p.email);
    await auth.updateUser(user.uid, { password: PASSWORD, displayName: p.name, emailVerified: true });
  } catch (e) {
    if (e.code !== 'auth/user-not-found') throw e;
    user = await auth.createUser({ email: p.email, password: PASSWORD, displayName: p.name, emailVerified: true });
  }
  return user.uid;
}

// ---------- isi data ----------
async function seed() {
  console.log(`Proyek: ${key.project_id}`);
  const uid = {};
  for (const p of PEOPLE) {
    uid[p.key] = await ensureUser(p);
    console.log(`  akun ${p.email}  (${p.division})`);
  }
  const person = (k) => PEOPLE.find((p) => p.key === k);
  const batch = db.batch();
  const now = FieldValue.serverTimestamp();

  // users + pins
  for (const p of PEOPLE) {
    batch.set(db.collection('users').doc(uid[p.key]), {
      name: p.name, email: p.email, role: p.division,
      profileCompleted: true,
      pin: p.pin, chatPin: p.pin, userPin: p.pin, pinAssignedAt: now,
      ...(p.roles ? { roles: p.roles } : {}),
      createdAt: now, updatedAt: now,
    }, { merge: true });
    batch.set(db.collection('pins').doc(p.pin), { uid: uid[p.key], createdAt: now });
  }

  // jendela absensi: hari ini + 6 hari ke depan, kecuali Minggu
  for (let d = 0; d < 7; d++) {
    const id = makassarDate(d);
    if (isSunday(id)) continue;
    batch.set(db.collection('attendance_windows').doc(id), {
      openAt: ts(at(id, '08:30')), closeAt: ts(at(id, '09:30')),
      lateGraceMinutes: 30, updatedAt: now,
    });
  }

  // riwayat absensi 5 hari kerja terakhir untuk karyawan
  const site = { budi: [-3.3194, 114.5906], sari: [-3.3186, 114.5944], andi: [-3.3291, 114.6012], rina: [-3.3168, 114.5901] };
  for (const k of Object.keys(site)) {
    let added = 0;
    for (let d = 1; added < 5 && d < 10; d++) {
      const id = makassarDate(-d);
      if (isSunday(id)) continue;
      added++;
      const late = (d + k.length) % 4 === 0;
      const when = at(id, late ? '09:12' : '08:41');
      const docId = `seed-${id}`;
      const rec = {
        uid: uid[k], type: 'checkin', status: late ? 'checkin terlambat' : 'checkin',
        date: ts(when), createdAt: ts(when), time: when.getTime(),
        latitude: site[k][0], longitude: site[k][1], project: 'Gedung Kantor Banjarmasin',
      };
      const userPath = db.collection('users').doc(uid[k]).collection('attendance').doc(docId);
      batch.set(userPath, rec);
      batch.set(db.collection('attendance_feed').doc(`seed-${k}-${id}`), {
        ...rec, userUid: uid[k], userName: person(k).name, userEmail: person(k).email,
        source: 'mobile', userAttendancePath: userPath.path,
      });
    }
  }

  // cuti & izin
  const leave = (id, k, kind, status, startOff, endOff, reason, decided) => {
    const s = at(makassarDate(startOff), '08:00');
    const e = at(makassarDate(endOff), '17:00');
    batch.set(db.collection('leave_requests').doc(id), {
      uid: uid[k], kind, reason, status,
      startAt: ts(s), endAt: ts(e),
      requesterName: person(k).name, requesterEmail: person(k).email,
      createdAt: ts(at(makassarDate(-2), '10:00')), updatedAt: now,
      attachments: [],
      ...(decided ? {
        decisionAt: ts(at(makassarDate(-1), '11:00')), decisionBy: uid.admin,
        decisionByEmail: person('admin').email, decisionByName: person('admin').name,
        decisionNote: decided,
      } : {}),
    });
  };
  leave('seed-leave-1', 'budi', 'cuti', 'pending', 5, 7, 'Acara keluarga di Martapura', null);
  leave('seed-leave-2', 'sari', 'izin', 'approved', 1, 1, 'Kontrol ke dokter gigi', 'Disetujui, semoga lekas pulih');
  leave('seed-leave-3', 'andi', 'cuti', 'rejected', 3, 4, 'Liburan', 'Bertepatan dengan pengiriman material proyek');

  // permintaan material
  const mat = (id, k, status, project, items, approved) => {
    batch.set(db.collection('material_requests').doc(id), {
      companyName: 'CV Cipta Vera Mandiri', projectName: project,
      requestDate: ts(at(makassarDate(-3), '09:00')),
      requesterName: person(k).name, requesterUid: uid[k],
      approverName: person('admin').name,
      items: items.map(([name, quantity], i) => ({ no: i + 1, name, quantity, status: 'pending' })),
      status,
      createdAt: ts(at(makassarDate(-3), '09:00')), updatedAt: now,
      approvedBy: approved ? person('admin').name : null,
      approvedByUid: approved ? uid.admin : null,
      approvedAt: approved ? ts(at(makassarDate(-2), '14:00')) : null,
      receivedBy: null, receivedByUid: null, receivedAt: null,
    });
  };
  mat('seed-material-1', 'andi', 'pending', 'Gedung Kantor Banjarmasin',
    [['Semen Tiga Roda 50kg', '40 sak'], ['Besi beton 10mm', '120 batang'], ['Pasir cor', '6 m3']], false);
  mat('seed-material-2', 'budi', 'approved', 'Renovasi Gudang Liang Anggang',
    [['Cat tembok putih 25kg', '8 pail'], ['Kuas roll 9 inci', '12 buah']], true);

  // kalender
  const ev = (id, off, title, category, time, location, divisions, description) =>
    batch.set(db.collection('calendar_events').doc(id), {
      title, date: ts(at(makassarDate(off), '00:00')), category, time, location,
      divisions, description, createdBy: uid.admin, createdAt: now, updatedAt: now,
    });
  ev('seed-event-1', 2, 'Rapat koordinasi mingguan', 'meeting', '09:00', 'Ruang rapat kantor', ['all'], 'Pembahasan progres proyek berjalan.');
  ev('seed-event-2', 4, 'Inspeksi lapangan Gedung Kantor', 'project', '13:30', 'Lokasi proyek Banjarmasin', ['project_officer', 'head_officer'], 'Cek progres struktur lantai 2.');
  ev('seed-event-3', 6, 'Tutup buku bulanan', 'finance', '15:00', 'Kantor', ['finance', 'administrations'], 'Rekap pengeluaran material.');
  ev('seed-event-4', 9, 'Pelatihan K3', 'training', '08:30', 'Aula kantor', ['all'], 'Wajib untuk seluruh karyawan lapangan.');

  // chat DM admin <-> budi
  const ids = [uid.admin, uid.budi].sort();
  const chatId = ids.join('_');
  const msgs = [
    ['budi', 'Pak, material untuk gudang sudah saya ajukan ya.', '-60'],
    ['admin', 'Siap, sudah saya setujui barusan.', '-45'],
    ['budi', 'Terima kasih, Pak. Besok saya cek ke lokasi.', '-30'],
  ];
  const minutesAgo = (m) => new Date(Date.now() + Number(m) * 60000);
  const info = (k) => ({ pin: person(k).pin, name: person(k).name, avatarUrl: '', role: 'member', joinedAt: now });
  batch.set(db.collection('chats').doc(chatId), {
    type: 'dm', members: ids, createdAt: now,
    lastMessage: msgs[2][1], lastMessageAt: ts(minutesAgo(msgs[2][2])), lastSenderId: uid.budi,
    memberInfo: { [uid.admin]: info('admin'), [uid.budi]: info('budi') },
    unread: { [uid.admin]: 1, [uid.budi]: 0 },
  });
  msgs.forEach(([k, text, m], i) => {
    batch.set(db.collection('chats').doc(chatId).collection('messages').doc(`seed-msg-${i + 1}`), {
      text, senderId: uid[k], type: 'text', createdAt: ts(minutesAgo(m)),
    });
  });

  // profil perusahaan
  batch.set(db.collection('company_profiles').doc('seed-cvm'), {
    displayName: 'Cipta Vera Mandiri', legalType: 'CV',
    tagline: 'Kontraktor dan pemasok material bangunan',
    summary: 'Data contoh dari seeder. Ganti lewat dashboard admin.',
    history: 'Data contoh dari seeder.',
    coreValues: ['Tepat waktu', 'Jujur', 'Aman'],
    focusAreas: ['Konstruksi gedung', 'Renovasi', 'Pengadaan material'],
    brandColor: '#1C63FF', isPublished: true, sortOrder: 0,
    createdAt: now, updatedAt: now,
  });

  await batch.commit();
  console.log('\nSelesai. Semua akun uji memakai kata sandi:', PASSWORD);
}

// ---------- hapus data seed ----------
async function clean() {
  console.log(`Menghapus data seed dari ${key.project_id} ...`);
  const del = async (q) => { const s = await q.get(); await Promise.all(s.docs.map((d) => d.ref.delete())); return s.size; };
  const prefixed = async (col) => {
    const s = await db.collection(col).get();
    const docs = s.docs.filter((d) => d.id.startsWith('seed-'));
    await Promise.all(docs.map((d) => d.ref.delete()));
  };
  const uids = [];
  for (const p of PEOPLE) {
    try { uids.push((await auth.getUserByEmail(p.email)).uid); } catch (_) { /* sudah tidak ada */ }
    await db.collection('pins').doc(p.pin).delete();
  }
  for (const u of uids) {
    await del(db.collection('users').doc(u).collection('attendance'));
    await db.collection('users').doc(u).delete();
  }
  if (uids.length >= 2) {
    const all = uids.slice().sort();
    for (let i = 0; i < all.length; i++) for (let j = i + 1; j < all.length; j++) {
      const ref = db.collection('chats').doc(`${all[i]}_${all[j]}`);
      await del(ref.collection('messages'));
      await ref.delete();
    }
  }
  for (const c of ['attendance_feed', 'leave_requests', 'material_requests', 'calendar_events', 'company_profiles']) await prefixed(c);
  if (uids.length) await auth.deleteUsers(uids);
  console.log('Selesai. Jendela absensi (attendance_windows) dibiarkan.');
}

(CLEAN ? clean() : seed()).then(() => process.exit(0)).catch((e) => {
  console.error('Gagal:', e.message || e);
  process.exit(1);
});
