import React, { useState } from 'react';
import { Platform, Text, View } from 'react-native';
import { useNavigation } from '@react-navigation/native';
import type { NativeStackNavigationProp } from '@react-navigation/native-stack';
import * as DocumentPicker from 'expo-document-picker';
import * as FileSystem from 'expo-file-system';
import { api } from '../api/client';
import type {
  Award, HistoryImportBatch, Id,
} from '../api/types';
import {
  Button, Card, confirmAction, EmptyState, ErrorState,
  Loading, Notice, Screen, TextField,
} from '../components/ui';
import { useAuth } from '../context/AuthContext';
import { useAsync } from '../hooks/useAsync';
import type { MainStackParamList } from '../navigation/types';
import { typography } from '../theme';
import { displayName } from '../utils/displayName';
import { formatDate } from '../utils/format';

type Nav = NativeStackNavigationProp<MainStackParamList>;
const useNav = () => useNavigation<Nav>();
const errText = (e: unknown, fallback: string) =>
  (e instanceof Error ? e.message : fallback);

/** Pick a CSV and read it as text (web asset File, native file URI),
 * same approach as Upload volunteers. */
async function pickCsvText(): Promise<
  { text: string; name?: string } | undefined> {
  const picked = await DocumentPicker.getDocumentAsync({
    type: ['text/csv', 'text/comma-separated-values', 'text/plain'],
    copyToCacheDirectory: true,
  });
  if (picked.canceled || !picked.assets?.[0]) return undefined;
  const asset = picked.assets[0];
  const webFile = (asset as { file?: Blob }).file;
  const text = Platform.OS === 'web'
    ? (webFile ? await webFile.text()
      : await (await fetch(asset.uri)).text())
    : await FileSystem.readAsStringAsync(asset.uri);
  return { text, name: asset.name };
}

const RECORD_LABEL: Record<string, string> = {
  matched: 'Ready to import',
  duplicate: 'Duplicate — already recorded, will skip',
  conflict: 'Needs fixing — will not import',
  imported: 'Imported',
  skipped: 'Skipped',
};

/** O10: import past meals (history) with preview/confirm, then
 * awards + thank-you drafts are one tap away. Uses the existing
 * imports/ API; preview writes no service records. */
export function HistoryImportScreen() {
  const navigation = useNav();
  const { currentProgram } = useAuth();
  const slug = currentProgram?.slug;
  const [csv, setCsv] = useState('');
  const [filename, setFilename] = useState<string | undefined>();
  const [preview, setPreview] = useState<HistoryImportBatch | undefined>();
  const [result, setResult] = useState<HistoryImportBatch | undefined>();
  const [awards, setAwards] = useState<Award[] | undefined>();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | undefined>();
  const [notice, setNotice] = useState<string | undefined>();
  const recent = useAsync(
    () => (slug ? api.historyImports(slug) : Promise.resolve([])), [slug]);

  const pickFile = async () => {
    setError(undefined);
    try {
      const picked = await pickCsvText();
      if (!picked) return;
      setCsv(picked.text);
      setFilename(picked.name);
      setPreview(undefined); setResult(undefined);
    } catch (e) { setError(errText(e, 'Could not read that file.')); }
  };

  const runPreview = async () => {
    if (!csv.trim()) {
      setError('Pick a CSV file or paste CSV rows first.');
      return;
    }
    setBusy(true); setError(undefined); setNotice(undefined);
    setResult(undefined);
    try {
      setPreview(await api.historyImportPreview(csv, slug, filename));
    } catch (e) {
      setError(errText(e, 'Preview failed. Nothing was imported.'));
    } finally { setBusy(false); }
  };

  const confirm = async () => {
    if (!preview) return;
    const ok = await confirmAction(
      'Import this history?',
      `${preview.matched_rows} past service(s) will be added to `
      + `family history and thank-you levels. `
      + `${preview.duplicate_rows} duplicate(s) and `
      + `${preview.conflict_rows} row(s) needing fixes will be skipped.`,
      'Import history');
    if (!ok) return;
    setBusy(true); setError(undefined); setNotice(undefined);
    try {
      const done = await api.historyImportConfirm(preview.id);
      setResult(done);
      setPreview(undefined);
      setNotice(
        `Imported ${done.imported_rows} past service(s). `
        + 'Thank-you levels below include them.');
      setAwards(await api.awards(undefined, slug).catch(() => []));
      await recent.reload();
    } catch (e) {
      setError(errText(e,
        'Import failed. Check Recent imports before retrying, so '
        + 'nothing is imported twice.'));
    } finally { setBusy(false); }
  };

  const generateThankYou = async () => {
    setBusy(true); setError(undefined);
    try {
      const posts = await api.generateRecognition(slug);
      setNotice(posts.length
        ? `${posts.length} thank-you draft(s) created. Review and `
          + 'approve them in Thank-you posts.'
        : 'No new thank-you drafts were needed.');
    } catch (e) {
      setError(errText(e, 'Could not create thank-you drafts.'));
    } finally { setBusy(false); }
  };

  const batchCard = (batch: HistoryImportBatch, title: string) => (
    <Card>
      <Text style={typography.heading}>{title}</Text>
      <Text style={typography.body}>
        {batch.total_rows} rows: {batch.matched_rows} ready,{' '}
        {batch.duplicate_rows} duplicate, {batch.conflict_rows} need
        fixing{batch.status === 'approved'
          ? ` · ${batch.imported_rows} imported` : ''}.
      </Text>
      {(batch.records ?? []).slice(0, 100).map((r) => (
        <View key={String(r.id)} style={{ gap: 2 }}>
          <Text style={typography.body}>
            {r.row_number}. {r.service_date
              ? formatDate(r.service_date) : 'No date'} ·{' '}
            {displayName(r.family_name)} · {r.shelter_name || 'No shelter'}
          </Text>
          <Text style={typography.small}>
            {RECORD_LABEL[r.status] ?? r.status}
            {r.message ? ` — ${r.message}` : ''}
          </Text>
        </View>
      ))}
      {(batch.records ?? []).length > 100 ? (
        <Text style={typography.small}>
          Showing first 100 rows; counts above cover the whole file.
        </Text>
      ) : null}
    </Card>
  );

  return (
    <Screen>
      <Text style={typography.title}>Import past meals</Text>
      <Text style={typography.body}>
        Add Signups served before Annalakshmi, so family history and
        thank-you levels are right. CSV columns: date, shelter,
        family, phone (optional), meals (optional). Family and
        shelter names must match this program exactly; rows that do
        not match are flagged in the preview, never guessed.
      </Text>
      <Button title="Pick a CSV file" variant="secondary"
        onPress={() => void pickFile()} />
      <TextField label="…or paste CSV here (optional)" value={csv}
        onChangeText={(v) => {
          setCsv(v); setFilename(undefined);
          setPreview(undefined); setResult(undefined);
        }} multiline autoCapitalize="none"
        placeholder={'date,shelter,family,phone,meals\n'
          + "2026-11-01,Sophia's Way,Sharma family,+14255550123,50"} />
      {notice ? <Notice message={notice} tone="success" /> : null}
      {error ? <Notice message={error} tone="error" /> : null}
      <Button title="Preview (imports nothing)" variant="secondary" loading={busy}
        onPress={() => void runPreview()} />
      {preview ? (
        <>
          {batchCard(preview, 'Preview')}
          <Button title={`Confirm import (${preview.matched_rows} ready)`}
            loading={busy} disabled={preview.matched_rows === 0}
            onPress={() => void confirm()} />
          {preview.matched_rows === 0 ? (
            <Text style={typography.small}>
              No rows are ready. Fix the flagged rows (names, shelter,
              date) and preview again.
            </Text>
          ) : null}
        </>
      ) : null}
      {result ? batchCard(result, 'Import complete') : null}
      {awards ? (
        <Card>
          <Text style={typography.heading}>
            Thank-you levels (last 12 months)
          </Text>
          {awards.length === 0
            ? <Text style={typography.body}>No services counted yet.</Text>
            : awards.slice(0, 20).map((a) => (
              <Text key={String(a.family_id)} style={typography.body}>
                {a.rank ? `${a.rank}. ` : ''}{displayName(a.family_name)}
                {a.tier && a.tier !== 'none' ? ` · ${a.tier}` : ''}
                {' · '}{a.services_last_12m ?? 0} service(s)
                {a.meals_served ? ` · ${a.meals_served} meals` : ''}
              </Text>
            ))}
          <Button title="Create thank-you drafts" variant="secondary"
            loading={busy} onPress={() => void generateThankYou()} />
          <Button title="Review thank-you posts" variant="secondary"
            onPress={() => navigation.navigate('RecognitionQueue')} />
        </Card>
      ) : null}
      <Text style={typography.heading}>Recent imports</Text>
      {recent.loading ? <Loading />
        : recent.error
          ? <ErrorState message={recent.error} onRetry={recent.reload} />
          : (recent.data ?? []).length === 0
            ? <EmptyState title="No history imports yet"
                message="Next: preview a history file above. Previewed and confirmed imports will appear here." />
            : (recent.data ?? []).map((b) => (
              <Card key={String(b.id)}>
                <Text style={typography.body}>
                  {b.filename || 'History import'} · {b.status}
                </Text>
                <Text style={typography.small}>
                  {b.total_rows} rows · {b.matched_rows} ready ·{' '}
                  {b.duplicate_rows} duplicate · {b.conflict_rows} need
                  fixing · {b.imported_rows} imported
                  {b.created_at ? ` · ${formatDate(b.created_at.slice(0, 10))}` : ''}
                </Text>
              </Card>
            ))}
    </Screen>
  );
}

