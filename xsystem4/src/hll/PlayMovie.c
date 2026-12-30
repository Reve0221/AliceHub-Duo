/* Copyright (C) 2019 Nunuhara Cabbage <nunuhara@haniwa.technology>
 *
 * This program is free software; you can redistribute it and/or modify
 * it under the terms of the GNU General Public License as published by
 * the Free Software Foundation; either version 2 of the License, or
 * (at your option) any later version.
 *
 * This program is distributed in the hope that it will be useful,
 * but WITHOUT ANY WARRANTY; without even the implied warranty of
 * MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
 * GNU General Public License for more details.
 *
 * You should have received a copy of the GNU General Public License
 * along with this program; if not, see <http://gnu.org/licenses/>.
 */

#include "system4/ain.h"
#include "system4/string.h"

#include "hll.h"
#include "movie.h"
#include "gfx/gfx.h"

static struct movie_context *mc;

static int PlayMovie_Init(void)
{
	return 1;
}

static int PlayMovieNew_Init1(int a0)
{
	(void)a0;
	return 1;
}

static int PlayMovieNew_Init2(int a0, int a1)
{
	(void)a0;
	(void)a1;
	return 1;
}

static int PlayMovieNew_Init3(int a0, int a1, int a2)
{
	(void)a0;
	(void)a1;
	(void)a2;
	return 1;
}

static void *PlayMovieNew_ResolveInit(const struct ain_hll_function *f)
{
	switch (f->nr_arguments) {
	case 0: return PlayMovie_Init;
	case 1: return PlayMovieNew_Init1;
	case 2: return PlayMovieNew_Init2;
	case 3: return PlayMovieNew_Init3;
	default: return PlayMovie_Init;
	}
}

static int PlayMovie_Load(struct string *filename)
{
	if (!filename || !filename->text[0])
		return 0;
	if (mc)
		movie_free(mc);
	mc = movie_load(filename->text);
	return !!mc;
}

static int PlayMovieNew_Load2(struct string *filename, int a1)
{
	(void)a1;
	return PlayMovie_Load(filename);
}

static int PlayMovieNew_LoadIntStr(int a0, struct string *filename)
{
	(void)a0;
	return PlayMovie_Load(filename);
}

static void *PlayMovieNew_ResolveLoad(const struct ain_hll_function *f)
{
	if (f->nr_arguments == 2) {
		if (f->arguments[0].type.data != AIN_STRING &&
		    f->arguments[1].type.data == AIN_STRING)
			return PlayMovieNew_LoadIntStr;
		return PlayMovieNew_Load2;
	}
	return PlayMovie_Load;
}

static int PlayMovie_Play(void)
{
	if (!mc)
		return false;
	return movie_play(mc);
}

static int PlayMovieNew_Play1(int a0)
{
	(void)a0;
	return PlayMovie_Play();
}

static void *PlayMovieNew_ResolvePlay(const struct ain_hll_function *f)
{
	if (f->nr_arguments == 1)
		return PlayMovieNew_Play1;
	return PlayMovie_Play;
}

static void PlayMovie_Stop(void)
{
	if (mc)
		movie_free(mc);
	mc = NULL;
}

// PlayMovie is used like this:
//
//   PlayMovie.Load(filename);
//   PlayMovie.Play();
//   while (PlayMovie.IsPlay()) {
//       system.Peek();
//       system.Sleep(1);
//   }
//
// SACT.Update is not called inside the loop, so we do rendering in IsPlay().
static int PlayMovie_IsPlay(void)
{
	if (!mc)
		return false;
	if (movie_is_end(mc))
		return false;
	if (!movie_draw(mc, NULL))
		return false;
	return !movie_is_end(mc);
}

static bool PlayMovie_SetVolume(int volume)
{
	return movie_set_volume(mc, volume);
}

static bool PlayMovieNew_SetVolumeFloat(float volume)
{
	if (volume < 0.0f)
		volume = 0.0f;
	if (volume > 1.0f)
		volume = 1.0f;
	return movie_set_volume(mc, (int)(volume * 100.0f + 0.5f));
}

static void *PlayMovieNew_ResolveSetVolume(const struct ain_hll_function *f)
{
	if (f->nr_arguments == 1 && f->arguments[0].type.data == AIN_FLOAT)
		return PlayMovieNew_SetVolumeFloat;
	return PlayMovie_SetVolume;
}

static void PlayMovie_SetCrop(int left, int right, int top, int bottom)
{
	movie_set_crop(mc, left, right, top, bottom);
}

static void PlayMovie_Release(void)
{
	if (mc)
		movie_free(mc);
	mc = NULL;
}

HLL_LIBRARY(PlayMovie,
	    HLL_EXPORT(_ModuleFini, PlayMovie_Release),
	    HLL_EXPORT(Init, PlayMovie_Init),
	    HLL_EXPORT(Load, PlayMovie_Load),
	    HLL_EXPORT(Play, PlayMovie_Play),
	    HLL_EXPORT(Stop, PlayMovie_Stop),
	    HLL_EXPORT(IsPlay, PlayMovie_IsPlay),
	    HLL_EXPORT(SetVolume, PlayMovie_SetVolume),
	    HLL_EXPORT(SetCrop, PlayMovie_SetCrop),
	    HLL_EXPORT(Release, PlayMovie_Release)
	);

HLL_LIBRARY(PlayMovieNew,
	    HLL_EXPORT(_ModuleFini, PlayMovie_Release),
	    HLL_OVERLOAD(Init, PlayMovieNew_ResolveInit),
	    HLL_OVERLOAD(Load, PlayMovieNew_ResolveLoad),
	    HLL_OVERLOAD(Play, PlayMovieNew_ResolvePlay),
	    HLL_EXPORT(Stop, PlayMovie_Stop),
	    HLL_EXPORT(IsPlay, PlayMovie_IsPlay),
	    HLL_OVERLOAD(SetVolume, PlayMovieNew_ResolveSetVolume),
	    HLL_EXPORT(SetCrop, PlayMovie_SetCrop),
	    HLL_EXPORT(Release, PlayMovie_Release)
	);
