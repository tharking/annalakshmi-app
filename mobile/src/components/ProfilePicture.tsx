import React, { useEffect, useRef, useState } from 'react';
import {
  AccessibilityInfo, Animated, Image, Platform, Pressable, StyleSheet,
  Text, View,
} from 'react-native';
import * as ImagePicker from 'expo-image-picker';
import { api, API_BASE_URL } from '../api/client';
import { colors, spacing, typography } from '../theme';
import { profileCharacter } from '../utils/profileCharacter';
import {
  ensureCameraPermission, ensurePhotoPermission, isPermissionError,
  openAppSettings, PERMISSION_DENIED, type PermissionKind,
} from '../utils/permissions';
import { Button, Card, Notice, TextLink, confirmAction } from './ui';

/** Animated default character: parameterized Views (no assets),
 * gentle bob + diya/accessory sway. Stops for reduced motion. */
export function ProfileCharacterAvatar({ name, size = 96 }: {
  name: string; size?: number;
}) {
  const c = profileCharacter(name);
  const bob = useRef(new Animated.Value(0)).current;
  const sway = useRef(new Animated.Value(0)).current;
  useEffect(() => {
    let loop: Animated.CompositeAnimation | undefined;
    let cancelled = false;
    void AccessibilityInfo.isReduceMotionEnabled().then((reduced) => {
      if (reduced || cancelled) return;
      loop = Animated.loop(Animated.sequence([
        Animated.parallel([
          Animated.timing(bob, {
            toValue: 1, duration: 1400, useNativeDriver: true,
          }),
          Animated.timing(sway, {
            toValue: 1, duration: 1400, useNativeDriver: true,
          }),
        ]),
        Animated.parallel([
          Animated.timing(bob, {
            toValue: 0, duration: 1400, useNativeDriver: true,
          }),
          Animated.timing(sway, {
            toValue: 0, duration: 1400, useNativeDriver: true,
          }),
        ]),
      ]));
      loop.start();
    });
    return () => { cancelled = true; loop?.stop(); };
  }, [bob, sway]);
  const u = size / 96;
  const translateY = bob.interpolate({
    inputRange: [0, 1], outputRange: [0, -3 * u],
  });
  const rotate = sway.interpolate({
    inputRange: [0, 1], outputRange: ['-4deg', '4deg'],
  });
  const accessoryGlyph = {
    diya: '🪔', lotus: '🪷', pot: '🍲', leaf: '🌿', none: '',
  }[c.accessory];
  return (
    <View
      accessibilityRole="image"
      accessibilityLabel={`Annalakshmi character for ${name}`}
      style={[styles.avatar, {
        width: size, height: size, borderRadius: size / 2,
        backgroundColor: c.background,
      }]}>
      {c.motif === 'arch' ? (
        <View style={[styles.arch, {
          width: 72 * u, height: 84 * u, borderRadius: 36 * u,
          borderColor: c.outfitAccent,
        }]} />
      ) : null}
      {c.motif === 'dots' ? (
        <>
          {[14, 76].map((left) => (
            <View key={left} style={[styles.dot, {
              left: left * u, top: 16 * u,
              width: 6 * u, height: 6 * u, borderRadius: 3 * u,
              backgroundColor: c.outfitAccent,
            }]} />
          ))}
        </>
      ) : null}
      <Animated.View style={{ transform: [{ translateY }], alignItems: 'center' }}>
        {/* Hair */}
        {c.hairStyle === 'bun' ? (
          <View style={[styles.bun, {
            width: 20 * u, height: 20 * u, borderRadius: 10 * u,
            backgroundColor: c.hairColor, marginBottom: -8 * u,
          }]} />
        ) : null}
        <View style={{
          width: (c.hairStyle === 'curly' ? 52 : 46) * u,
          height: (c.hairStyle === 'long' ? 58 : 46) * u,
          borderRadius: 26 * u,
          backgroundColor: c.hairStyle === 'covered'
            ? c.outfit : c.hairColor,
          alignItems: 'center', justifyContent: 'center',
        }}>
          {/* Face */}
          <View style={{
            width: 38 * u, height: 40 * u, borderRadius: 19 * u,
            backgroundColor: c.skin, alignItems: 'center',
            justifyContent: 'center',
          }}>
            <View style={[styles.eyes, { gap: 10 * u }]}>
              {[0, 1].map((i) => (
                <View key={i} style={{
                  width: 4 * u, height: 5 * u, borderRadius: 2 * u,
                  backgroundColor: '#2A1A12',
                }} />
              ))}
            </View>
            <View style={{
              width: 14 * u, height: 8 * u, marginTop: 3 * u,
              borderBottomWidth: Math.max(2, 2.5 * u),
              borderColor: '#7A3B2E', borderRadius: 7 * u,
            }} />
            {/* Bindi */}
            <View style={{
              position: 'absolute', top: 11 * u,
              width: 4 * u, height: 4 * u, borderRadius: 2 * u,
              backgroundColor: colors.maroon,
            }} />
          </View>
        </View>
        {/* Outfit with gold sash */}
        <View style={{
          width: 58 * u, height: 30 * u, marginTop: -4 * u,
          borderTopLeftRadius: 24 * u, borderTopRightRadius: 24 * u,
          backgroundColor: c.outfit, overflow: 'hidden',
        }}>
          <View style={{
            position: 'absolute', left: -6 * u, top: 8 * u,
            width: 72 * u, height: 7 * u,
            backgroundColor: c.outfitAccent,
            transform: [{ rotate: '-18deg' }],
          }} />
        </View>
      </Animated.View>
      {accessoryGlyph ? (
        <Animated.Text style={[styles.accessory, {
          fontSize: 22 * u, right: 6 * u, bottom: 8 * u,
          transform: [{ rotate }],
        }]}>
          {accessoryGlyph}
        </Animated.Text>
      ) : null}
    </View>
  );
}

/** Optional profile picture, added from Profile. Never asked at
 * signup. Default is the person's animated character; an uploaded
 * picture is the bubble beside their name/family for signed-in
 * volunteers (Signups, Sewa Feed, lists), never public or in
 * thank-you posts. Copy below says so before upload (consent). */
export function ProfilePictureCard({ name, pictureUrl, onChanged,
  compact, subtitle, children }: {
  name: string;
  pictureUrl?: string | null;
  onChanged: () => Promise<void>;
  compact?: boolean;
  subtitle?: string;
  children?: React.ReactNode;
}) {
  const [actionsOpen, setActionsOpen] = useState(!compact);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | undefined>();
  const [notice, setNotice] = useState<string | undefined>();
  const [deniedKind, setDeniedKind] = useState<PermissionKind | undefined>();

  const uploadAsset = async (asset: ImagePicker.ImagePickerAsset) => {
    setBusy(true); setError(undefined); setNotice(undefined);
    try {
      const form = new FormData();
      const fileName = asset.fileName ?? `profile-${Date.now()}.jpg`;
      const webFile = (asset as { file?: Blob }).file;
      if (webFile) {
        form.append('image', webFile, fileName);
      } else if (asset.uri.startsWith('blob:')
        || asset.uri.startsWith('data:')) {
        form.append('image', await (await fetch(asset.uri)).blob(), fileName);
      } else {
        form.append('image', {
          uri: asset.uri, name: fileName,
          type: asset.mimeType ?? 'image/jpeg',
        } as unknown as Blob);
      }
      await api.uploadProfilePicture(form);
      await onChanged();
      setNotice('Profile picture saved. Signed-in volunteers now see it beside your name and family in the app.');
    } catch (e) {
      setError(e instanceof Error ? e.message
        : 'Could not save that picture. Please try again.');
    } finally { setBusy(false); }
  };

  const pick = async () => {
    setError(undefined); setDeniedKind(undefined);
    try {
      const result = await ImagePicker.launchImageLibraryAsync({
        mediaTypes: ['images'], quality: 0.85,
        allowsEditing: true, aspect: [1, 1],
      });
      if (!result.canceled && result.assets?.[0]) {
        await uploadAsset(result.assets[0]);
      }
    } catch (e) {
      if (!isPermissionError(e)) {
        setError('Could not open your pictures.');
        return;
      }
      const step = await ensurePhotoPermission();
      if (step === 'granted') void pick();
      else setDeniedKind('photos');
    }
  };

  const takePhoto = async () => {
    setError(undefined); setDeniedKind(undefined);
    const step = await ensureCameraPermission();
    if (step !== 'granted') { setDeniedKind('camera'); return; }
    try {
      const result = await ImagePicker.launchCameraAsync({
        mediaTypes: ['images'], quality: 0.85,
        allowsEditing: true, aspect: [1, 1],
      });
      if (!result.canceled && result.assets?.[0]) {
        await uploadAsset(result.assets[0]);
      }
    } catch (e) {
      if (isPermissionError(e)) setDeniedKind('camera');
      else setError('Could not open the camera.');
    }
  };

  const remove = async () => {
    const ok = await confirmAction(
      'Remove profile picture?',
      'Your Annalakshmi character comes back. '
      + 'The uploaded picture is deleted.',
      'Remove picture');
    if (!ok) return;
    setBusy(true); setError(undefined);
    try {
      await api.removeProfilePicture();
      await onChanged();
      setNotice('Profile picture removed.');
    } catch (e) {
      setError(e instanceof Error ? e.message
        : 'Could not remove it. Please try again.');
    } finally { setBusy(false); }
  };

  const avatarSize = compact ? 64 : 96;
  const avatar = pictureUrl ? (
    <Image source={{ uri: pictureUrl.startsWith('http')
        ? pictureUrl
        : API_BASE_URL.replace(/\/api\/v1\/?$/, '') + pictureUrl }}
      style={{ width: avatarSize, height: avatarSize,
        borderRadius: avatarSize / 2 }}
      accessibilityLabel={`Profile picture for ${name}`} />
  ) : (
    <ProfileCharacterAvatar name={name} size={avatarSize} />
  );
  return (
    <Card>
      {compact ? null : (
        <Text style={typography.heading}>Profile picture (optional)</Text>
      )}
      <View style={styles.row}>
        {compact ? (
          <Pressable accessibilityRole="button"
            accessibilityLabel={pictureUrl
              ? 'Change profile picture' : 'Add a profile picture'}
            accessibilityState={{ expanded: actionsOpen }}
            onPress={() => setActionsOpen((open) => !open)}>
            {avatar}
          </Pressable>
        ) : avatar}
        <View style={styles.flex}>
          <Text style={typography.body}>{name}</Text>
          {subtitle ? (
            <Text style={typography.small}>{subtitle}</Text>
          ) : null}
          <Text style={typography.small}>
            {compact
              ? 'Tap your picture to take, change or remove it. '
                + 'Signed-in volunteers see it beside your name '
                + 'and family in the app, never publicly or in '
                + 'thank-you posts.'
              : pictureUrl
                ? 'Signed-in volunteers see this beside your name '
                  + 'and family in the app (Signups, Sewa Feed, lists). '
                  + 'It is never public or in thank-you posts. '
                  + 'Remove it any time.'
                : 'This is your Annalakshmi character, picked from '
                  + 'your name. Add a picture only if you like; '
                  + 'signed-in volunteers will see it beside your name '
                  + 'and family in the app, never publicly.'}
          </Text>
        </View>
      </View>
      {children}
      {notice ? <Notice message={notice} tone="success" /> : null}
      {error ? <Notice message={error} tone="error" /> : null}
      {deniedKind ? (
        <>
          <Text style={typography.body}>
            {PERMISSION_DENIED[deniedKind]}
          </Text>
          <Button title="Open phone settings" variant="secondary"
            onPress={() => void openAppSettings()} />
        </>
      ) : null}
      {actionsOpen ? (<>
        {Platform.OS !== 'web' ? (
          <Button title="Take photo" variant="secondary"
            icon="camera-outline" loading={busy}
            onPress={() => void takePhoto()} />
        ) : null}
        <Button
          title={pictureUrl ? 'Change picture' : 'Add a picture'}
          variant="secondary" icon="images-outline" loading={busy}
          onPress={() => void pick()} />
        {pictureUrl ? (
          <TextLink title="Remove picture" danger
            onPress={() => void remove()} />
        ) : null}
      </>) : null}
    </Card>
  );
}

const styles = StyleSheet.create({
  avatar: {
    alignItems: 'center', justifyContent: 'flex-end',
    overflow: 'hidden',
  },
  arch: {
    position: 'absolute', top: 6, borderWidth: 2, opacity: 0.55,
  },
  dot: { position: 'absolute', opacity: 0.8 },
  bun: { zIndex: 1 },
  eyes: { flexDirection: 'row' },
  accessory: { position: 'absolute' },
  row: {
    flexDirection: 'row', gap: spacing.md, alignItems: 'center',
  },
  flex: { flex: 1, gap: spacing.xs },
  photo: { width: 96, height: 96, borderRadius: 48 },
});

/** Family avatar for Signups: uploaded profile picture when the
 * an adult set one (primary preferred), else the character
 * picked from the family name. Minors never have a picture. */
export function FamilyAvatar({ name, avatarUrl, size = 36 }: {
  name?: string | null; avatarUrl?: string | null; size?: number;
}) {
  const label = name?.trim() || 'Volunteer family';
  if (avatarUrl) {
    return (
      <Image source={{ uri: avatarUrl }}
        style={{ width: size, height: size, borderRadius: size / 2 }}
        accessibilityLabel={`Profile picture of ${label}`} />
    );
  }
  return <ProfileCharacterAvatar name={label} size={size} />;
}
